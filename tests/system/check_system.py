"""Check the system core, its loader and its blocks against an independent model.

The frame format is implemented here on its own. Nothing is shared with the Rust client."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import time

import peripherals
import programs

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
LIBRARY = ROOT / "lib/system"
CPU = ROOT / "designs/rv32i_ecp5/picorv32.v"
PROGRAMS = HERE / "programs"
IDENTIFY, STOP, WRITE, CHECK, RUN, STATUS = range(0x20, 0x26)
STOPPED, RUNNING, EXITED, TRAP, FAULT = range(5)
REPLIES = {0xA0: 24, 0xA1: 6, 0xA3: 2, 0xA4: 6, 0xA5: 6}
# The receiver drops a partial frame after 4096 bit times of silence.
GAP_BITS = 4200
# Logic and block RAM as the build report names them.
BOARDS = {"ice40hx8k": ("ICESTORM_LC", "ICESTORM_RAM"), "ulx3s": ("TRELLIS_COMB", "DP16KD")}
CPB = 8
ANALYZER = ROOT / "lib/debug/ff_live_scope.v"
# Replies of the analyzer in front of 8 probes and 1024 samples.
ANALYZER_REPLIES = {0x81: 15, **dict.fromkeys(range(0x82, 0x87), 2), 0x90: 3 + 1024}


def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1 ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def frame(kind, payload=b""):
    body = bytes([kind]) + len(payload).to_bytes(2, "little") + payload
    return b"\xa5\x5a" + body + crc16(body).to_bytes(2, "little")


def split(data, replies=REPLIES):
    """Frames and console text of the board, strictly."""
    frames, text = [], b""
    while data:
        if data[:2] != b"\xa5\x5a":
            text, data = text + data[:1], data[1:]
            continue
        kind, size = data[2], int.from_bytes(data[3:5], "little")
        assert replies.get(kind) == size, f"unexpected reply {data[:8].hex()}"
        body, check = data[2:5 + size], data[5 + size:7 + size]
        assert len(check) == 2 and crc16(body).to_bytes(2, "little") == check, "device CRC"
        frames.append((kind, data[5:5 + size]))
        data = data[7 + size:]
    return frames, text


def status(kind, state, code=0, address=0):
    return 0x80 | kind, bytes([state, code]) + address.to_bytes(4, "little")


def program(name):
    """The bytes of a checked-in test program, without the padding."""
    words = [int(line, 16) for line in (PROGRAMS / f"{name}.hex").read_text().split()]
    while words and words[-1] == 0:
        words.pop()
    return b"".join(w.to_bytes(4, "little") for w in words)


def writes(data, address=0, chunk=128):
    return b"".join(frame(WRITE, (address + at).to_bytes(4, "little") + data[at:at + chunk]) for at in range(0, len(data), chunk))


def check_frame(size, address=0):
    return frame(CHECK, address.to_bytes(4, "little") + size.to_bytes(4, "little"))


def checked(data):
    return 0xA3, crc16(data).to_bytes(2, "little")


class Session:
    def __init__(self, name, first="echo", memory=8, limit=400000):
        self.name, self.first, self.memory, self.limit, self.ops = name, first, memory, limit, []

    def send(self, data, more=None):
        """Send bytes. With `more`, then wait until that many bytes came since the first one left."""
        if more is not None:
            self.ops.append((3, 0))
        self.ops += [(0, b) for b in data]
        if more is not None:
            self.ops.append((4, more))
        return self

    def wait(self, total):
        self.ops.append((2, total))
        return self

    def idle(self, clocks):
        self.ops.append((1, clocks))
        return self

    def load(self, data, run=True):
        self.send(frame(STOP), 13).send(writes(data)).send(check_frame(len(data)), 9)
        return self.send(frame(RUN), 13) if run else self

    def split(self, data):
        return split(data)

    def prepare(self, args, work):
        """Put the program into the folder and return the compiler's arguments for the system."""
        shutil.copy(PROGRAMS / f"{self.first}.hex", work / "program.hex")
        text = (HERE / "core_top.v").read_text().replace('"echo.hex"', '"program.hex"').replace(
            "MEMORY_KB=8", f"MEMORY_KB={self.memory}").replace("CLKS_PER_BIT=8", f"CLKS_PER_BIT={CPB}")
        (work / "core_top.v").write_text(text)
        return ["-DTOP=core_top", "core_top.v", LIBRARY / "ff_system_link.v", LIBRARY / "ff_system_core.v", CPU]

    def run(self, args):
        work = args.work / "rtl" / self.name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        (work / "host.txt").write_text("\n".join(f"{op} {value}" for op, value in self.ops) + "\n")
        # As Studio does: names that are keywords only in SystemVerilog must not be used.
        build = [args.iverilog, "-g2012", "-Wall", "-Wno-timescale", "-o", "sim.vvp", f"-DCPB={CPB}", f"-DLIMIT={self.limit}",
                 "-s", "system_tb", *self.prepare(args, work), HERE / "system_tb.v"]
        made = subprocess.run(build, cwd=work, capture_output=True, text=True)
        assert made.returncode == 0, made.stdout + made.stderr
        warnings = [line for line in (made.stdout + made.stderr).splitlines() if "ff_system" in line and "warning" in line]
        assert not warnings, "\n".join(warnings)
        done = subprocess.run([args.vvp, "-n", "sim.vvp"], cwd=work, capture_output=True, text=True, timeout=1200)
        (work / "log.txt").write_text(done.stdout + done.stderr)
        lines = [line.split() for line in done.stdout.splitlines()]
        errors = [" ".join(line) for line in lines if line and line[0] == "E"]
        assert not errors and done.returncode == 0, "; ".join(errors[:3]) or done.stderr
        unknown = next((line for line in lines if line and line[0] == "D" and "x" in line[1]), None)
        assert not unknown, f"unknown byte at {unknown[2]}"
        self.received = [(int(line[1], 16), int(line[2])) for line in lines if line and line[0] == "D"]
        self.sent = [(int(line[1], 16), int(line[2])) for line in lines if line and line[0] == "S"]
        return self.split(bytes(b for b, _ in self.received))


def rtl_cases():
    cases = []

    def case(session):
        def add(check):
            cases.append((session, check))
            return check
        return add

    ready = b"ready\r\n"
    typed = b"abc\xc3\xa5\xa5A\xa5\xa5B~\x00\xff"
    s = Session("boot").wait(7).send(typed, len(typed))

    @case(s)
    def check(s, frames, text):
        assert (frames, text) == ([], ready + typed), text

    s = Session("lone_marker").wait(7).send(b"\xa5").idle(GAP_BITS * CPB).send(b"z").wait(9)

    @case(s)
    def check(s, frames, text):
        assert text == ready + b"\xa5z", text

    def identity(state, memory):
        return 0xA0, bytes([1, state]) + memory.to_bytes(2, "little") + (12000000).to_bytes(4, "little") + \
            bytes.fromhex("1122334455667788") + bytes.fromhex("8877665544332211")

    for memory in (4, 8, 12, 64):
        s = Session(f"identify_{memory}", memory=memory).wait(7).send(frame(IDENTIFY), 31).send(frame(STOP), 13)
        s.send(frame(IDENTIFY), 31).send(frame(STATUS), 13)

        @case(s)
        def check(s, frames, text):
            assert frames == [identity(RUNNING, s.memory), status(STOP, STOPPED), identity(STOPPED, s.memory),
                              status(STATUS, STOPPED)], frames

    irq = program("irq")
    loaded = [status(STOP, STOPPED), checked(irq), status(RUN, RUNNING)]
    passed = b"Rtmsbw\n"
    s = Session("load_and_interrupts").wait(7).load(irq).wait(7 + 35 + 7).send(b"AY", 2).idle(3000)

    @case(s)
    def check(s, frames, text):
        assert (frames, text) == (loaded, ready + passed + b"BZ"), (frames, text)

    s = Session("restart_state", first="irq").wait(7).send(frame(STOP), 13).send(frame(RUN), 13).wait(7 + 26 + 7)

    @case(s)
    def check(s, frames, text):
        assert text == passed * 2, text

    top = random.Random(1).randbytes(256)
    s = Session("far_memory", memory=12).wait(7).send(frame(STOP), 13).send(writes(top, 12 * 1024 - 256))
    s.send(check_frame(256, 12 * 1024 - 256), 9).send(writes(b"\xff" * 4, 12 * 1024)).send(check_frame(256, 12 * 1024 - 256), 9)
    s.send(check_frame(7, 12 * 1024 - 256), 9).send(check_frame(0), 9)

    @case(s)
    def check(s, frames, text):
        assert frames[1:] == [checked(top), checked(top), checked(top[:7]), checked(b"")], frames

    s = Session("load_while_printing", first="faults").wait(1).send(b"p").idle(20000).load(irq).idle(60000)

    @case(s)
    def check(s, frames, text):
        assert frames == loaded and text.startswith(b"fxxx") and text.endswith(passed), (frames, text[-20:])
        assert set(text[1:-len(passed)]) == {ord("x")}
        stop_sent = next(c for i, (b, c) in enumerate(s.sent) if b == 0xA5)
        answered = next(c for (b, c) in s.received if b == 0xA5)
        # The command itself takes 70 bit times. 2 ms are 230.
        assert answered - stop_sent < (70 + 230) * CPB, answered - stop_sent

    faults = program("faults")
    for key, state, code, address in [("1", TRAP, 0, None), ("2", FAULT, 0, 0x10009010), ("3", FAULT, 0, 0x10001008),
                                      ("4", EXITED, 7, 0), ("5", RUNNING, 0, 0), ("6", TRAP, 0, None), ("7", FAULT, 0, 0x20000004)]:
        s = Session(f"stopped_by_{key}", first="faults").wait(1).send(key.encode()).idle(4000).send(frame(STATUS), 13)
        s.load(irq).wait(1 + 13 + 35 + 7)

        @case(s)
        def check(s, frames, text, state=state, code=code, address=address):
            kind, got = frames[0]
            if address is not None:
                assert (kind, got) == status(STATUS, state, code, address), got.hex()
            assert got[:2] == bytes([state, code])
            assert frames[1:] == loaded and text == b"f" + passed, (frames, text)

    bad = bytearray(frame(WRITE, bytes(4) + b"\x01\x02\x03\x04"))
    bad[9] ^= 0x10
    s = Session("damage").wait(7).send(frame(STOP), 13).send(writes(irq)).send(bytes(bad)).send(check_frame(len(irq)), 9)
    s.send(writes(irq)[:60]).idle(GAP_BITS * CPB).load(irq).wait(7 + 22 + 35 + 7)

    @case(s)
    def check(s, frames, text):
        assert frames[1] != checked(irq) and frames[2:] == loaded and text == ready + passed, (frames, text)

    s = Session("ignored").wait(7).send(writes(faults)).send(check_frame(8)).send(frame(RUN, b"\0")).send(frame(0x26)).send(b"q").wait(8)

    @case(s)
    def check(s, frames, text):
        assert (frames, text) == ([], ready + b"q"), (frames, text)

    # Frames of the analyzer are neither commands nor text here. Inside a write they are data.
    inner = (frame(RUN) + frame(1) + bytes(8))[:20]
    s = Session("foreign").wait(7)
    for kind in range(1, 7):
        s.send(frame(kind, bytes(18) if kind == 2 else b""))
    s.send(frame(STOP), 13).send(writes(inner)).send(check_frame(20), 9).send(frame(STATUS), 13)

    @case(s)
    def check(s, frames, text):
        assert text == ready and frames == [status(STOP, STOPPED), checked(inner), status(STATUS, STOPPED)], (frames, text)

    # The program reads nothing while 300 bytes arrive. The buffer keeps the first 255.
    noise = random.Random(2).randbytes(300).replace(b"\xa5", b"\0")
    s = Session("keys_overflow", first="faults").wait(1).send(b"w" + noise).wait(256).send(b"!", 1)

    @case(s)
    def check(s, frames, text):
        assert (frames, text) == ([], b"f" + noise[:255] + b"!"), len(text)
    return cases


class JoinedSession(Session):
    """The same system with the analyzer on its serial line. The probes are a counter that never stops."""

    def prepare(self, args, work):
        sources = super().prepare(args, work)
        path, text = work / "core_top.v", (work / "core_top.v").read_text()
        for old, new in ((".tx(uart_tx)", ".tx(system_tx)"), ("wire hold=1'b0;", "wire hold, system_tx, scope_tx;\n"
                "    assign uart_tx=system_tx&scope_tx;\n"
                "    always @(posedge clk) if (!system_tx && !scope_tx) $display(\"E both cores send\");\n"
                f"    ff_live_scope #(.WIDTH(8),.DEPTH_LOG2(10),.CLKS_PER_BIT({CPB})) scope(\n"
                "        .clk(clk),.rx(uart_rx),.probes(phase),.tx(scope_tx),.hold(busy),.busy(hold));\n")):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        path.write_text(text)
        return [*sources, ANALYZER]

    def split(self, data):
        return split(data, REPLIES | ANALYZER_REPLIES)


def joined_cases():
    scope = lambda kind, payload=b"": frame(kind, payload)
    # Trigger when the counter is 0x5a, with 100 samples before it.
    trigger = bytes(b for at in range(0, 8, 2) for b in [sum((2 if 0x5A >> at + k & 1 else 1) << 4 * k for k in (0, 1))])
    configure = scope(2, (100).to_bytes(2, "little") + trigger + bytes(12))
    arm, ack = scope(3), lambda kind, state: (0x80 | kind, bytes([state, 0]))
    capture = 7 + 3 + 1024

    def samples(frames):
        captures = [p for k, p in frames if k == 0x90]
        for p in captures:
            assert p[:3] == bytes([100, 0, 0]), p[:3].hex()
            data = p[3:]
            assert data[100] == 0x5A and all((a + 1) % 256 == b for a, b in zip(data, data[1:])), "damaged samples"
        return len(captures)

    irq, cases = program("irq"), []
    passed = b"Rtmsbw\n"

    # Each step of a load falls into a capture. At first the replaced program prints without a pause.
    s = JoinedSession("load_during_captures", first="faults").wait(1).send(b"p").idle(5000).send(configure).idle(3000)
    for step in (frame(STOP), writes(irq) + check_frame(len(irq)), frame(RUN)):
        s.send(arm).idle(5000).send(step).idle((capture + 200) * 10 * CPB)

    def check(s, frames, text):
        system = [f for f in frames if f[0] >= 0xA0]
        analyzer = [f for f in frames if f[0] < 0xA0 and f[0] != 0x90]
        assert system == [status(STOP, STOPPED), checked(irq), status(RUN, RUNNING)], system
        assert analyzer == [ack(2, 0)] + [ack(3, 1)] * 3 and samples(frames) == 3, analyzer
        assert text.startswith(b"fxxx") and text.endswith(passed) and set(text[1:-len(passed)]) == {ord("x")}, text[-20:]
    cases.append((s, check))

    # Text keeps coming during captures that are requested one after the other.
    s = JoinedSession("captures_while_printing", first="faults").wait(1).send(b"p").send(configure)
    for _ in range(4):
        s.idle(3000).send(arm).idle((capture + 100) * 10 * CPB)
        s.send(frame(STATUS))
    s.idle(5000)

    def check_text(s, frames, text):
        assert samples(frames) == 4 and set(text[1:]) == {ord("x")} and len(text) > 200, len(text)
        assert [f for f in frames if f[0] != 0x90] == [ack(2, 0), *[ack(3, 1), status(STATUS, RUNNING)] * 4], frames
    cases.append((s, check_text))

    # Typed text reaches the program, and frames of both cores do not.
    s = JoinedSession("typing_with_the_analyzer").wait(7)
    s.send(b"ab").send(scope(1), 22).send(b"c", 1).send(frame(IDENTIFY), 31).send(b"d", 1)

    def check_typing(s, frames, text):
        assert text == b"ready\r\nabcd" and [k for k, _ in frames] == [0x81, 0xA0], (frames, text)
    cases.append((s, check_typing))
    return cases


def check_joined(args):
    work = args.work / "joined"
    work.mkdir(exist_ok=True)
    asks = [frame(6), frame(STATUS)]
    (work / "ask.hex").write_text("\n".join(a[::-1].hex() for a in asks) + "\n")
    subprocess.run([args.iverilog, "-g2012", "-Wno-timescale", "-o", "sim.vvp", "-s", "joined_tb", HERE / "joined_tb.v",
                    LIBRARY / "ff_system_link.v", ANALYZER], cwd=work, check=True)
    out = subprocess.run([args.vvp, "-n", "sim.vvp"], cwd=work, check=True, capture_output=True, text=True).stdout
    lines = [line.split() for line in out.splitlines()]
    if errors := [" ".join(line) for line in lines if line[0] == "E"]:
        raise SystemExit("\n".join(errors[:5]))
    frames, text = split(bytes(int(line[1], 16) for line in lines if line[0] == "D"), REPLIES | ANALYZER_REPLIES)
    both = sorted(frames[64:])
    if text != bytes(range(0x10, 0x50)) or frames[:64] != [(0x86, bytes(2))] * 64 or \
            both != [(0x86, bytes(2))] * 64 + [status(STATUS, RUNNING)] * 64:
        raise SystemExit("a reply or text was lost when both cores sent at once")
    same = next(int(line[1]) for line in lines if line[0] == "SAME")
    assert same >= 2, f"{same}: both cores never wanted to send in the same clock"
    print(f"128 offsets passed, with {same} clocks in which both cores wanted to send")
    report(args, joined_cases(), "joined")


def image(elf):
    """The loaded bytes of a 32-bit little-endian ELF file that starts at address 0."""
    start, (size, count) = int.from_bytes(elf[28:32], "little"), struct.unpack("<HH", elf[42:46])
    data = bytearray()
    for at in range(start, start + size * count, size):
        kind, offset, _, address, length = struct.unpack("<5I", elf[at:at + 20])
        if kind == 1 and length:
            data += bytes(max(0, address + length - len(data)))
            data[address:address + length] = elf[offset:offset + length]
    return bytes(data + bytes(-len(data) % 4))


def assemble(args):
    """Rebuild the checked-in test programs."""
    target = ["--target=riscv32-none-elf", "-fuse-ld=lld"] if "clang" in Path(args.cc).name else []
    for source in sorted(PROGRAMS.glob("*.S")):
        linked = args.work / "program.elf"
        subprocess.run([args.cc, *target, "-march=rv32i", "-mabi=ilp32", "-mno-relax", "-nostdlib", "-static",
                        "-Wl,-T,flat.ld", "-o", linked, source.name], cwd=PROGRAMS, check=True)
        data = image(linked.read_bytes())
        words = [data[i:i + 4][::-1].hex() for i in range(0, len(data), 4)]
        source.with_suffix(".hex").write_text("\n".join(words + ["00000000"] * (1024 - len(words))) + "\n", newline="\n")
        print(source.name, len(data), "bytes")


def board_row(board):
    lines = [line.split("\t") for line in (ROOT / "lib/boards.tsv").read_text(encoding="utf-8").splitlines()]
    return dict(zip(lines[0], next(line for line in lines if line[0] == board)))


def build(args, project, out, scope):
    """Build with seed 1 and return the report's figures. Failed checks are figures too."""
    command = [args.cli, "build", project, "--seeds", "1", "--rebuild", "-o", out, *(["--scope"] if scope else [])]
    start = time.monotonic()
    with out.with_suffix(".log").open("wb") as log:
        code = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=3600).returncode
    report = json.loads((out / "flow.json").read_bytes()) if (out / "flow.json").is_file() else {}
    used = {r["name"]: r["used"] for r in report.get("utilization", [])}
    logic, ram = BOARDS[project.name.split("_")[0]]
    timing = report.get("timing") or {}
    return dict(exit=code, verdict=report.get("verdict"), clock=(timing.get("targets") or {}).get("clock"),
                mhz=timing.get("fmax"), timing=timing.get("state"), logic=logic, count=used.get(logic), bram=ram,
                blocks=used.get(ram, 0), simulation=(report.get("check") or {}).get("state"),
                formal=(report.get("formal") or {}).get("state"), seconds=round(time.monotonic() - start),
                sha256=report.get("sha256"))


def check_gate(args):
    """Does a complete small system fit, meet timing and pass the normal checks?"""
    rows = []
    for board, memory in (("ice40hx8k", 8), ("ulx3s", 32)):
        row = board_row(board)
        project = args.work / "gate" / f"{board}_{memory}"
        shutil.rmtree(project, ignore_errors=True)
        project.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([args.cli, "boards", "--create", board, project, "uart"], check=True, stdout=subprocess.DEVNULL)
        for old in project.glob("*.v"):
            old.unlink()
        mhz = float(row["mhz"])
        top = (HERE / "core_top.v").read_text().replace("module core_top ", "module demo ").replace(
            "CLKS_PER_BIT=8", f"CLKS_PER_BIT={round(mhz * 1e6 / 115200)}").replace("MEMORY_KB=8", f"MEMORY_KB={memory}").replace(
            "32'd12000000", f"32'd{round(mhz * 1e6)}").replace("echo.hex", "firmware.hex")
        (project / "demo.v").write_text(top)
        for source in (LIBRARY / "ff_system_link.v", LIBRARY / "ff_system_core.v", CPU):
            shutil.copy(source, project)
        words = (PROGRAMS / "faults.hex").read_text().split()
        (project / "firmware.hex").write_text("\n".join((words + ["00000000"] * 65536)[:memory * 256]) + "\n")
        pins = next(p for p in project.iterdir() if p.suffix in (".pcf", ".lpf"))
        receive = f"set_io uart_rx {row['uart_rx']}" if pins.suffix == ".pcf" else \
            f'LOCATE COMP "uart_rx" SITE "{row["uart_rx"]}";\nIOBUF PORT "uart_rx" IO_TYPE=LVCMOS33;'
        pins.write_text(pins.read_text() + receive + "\n")
        probes = [("core.address", 15, 0), ("core.valid", 0, 0), ("core.ready", 0, 0), ("phase", 7, 0), ("core.strobe", 3, 0)]
        (project / "scope.json").write_text(json.dumps(dict(
            version=1, board=board, clock="clk", clock_hz=round(mhz * 1e6), depth=256, pre=0, take_uart=True,
            probes=[dict(name=n, msb=m, lsb=l, trigger="x" * (m - l + 1)) for n, m, l in probes])))
        for kind in ("normal", "debug"):
            figures = build(args, project, args.work / "gate" / f"{board}_{memory}_{kind}", kind == "debug")
            rows.append(dict(system="core", board=board, kind=kind, memory_kb=memory, seed=1, **figures))
            print(rows[-1], flush=True)
    with (args.work / "size.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    if bad := [r for r in rows if r["verdict"] != "Verified" or r["timing"] != "met"]:
        raise SystemExit(f"{len(bad)} of {len(rows)} builds did not pass")


def check_peripherals(args):
    work = args.work / "peripherals"
    work.mkdir(exist_ok=True)
    blocks = sorted(set(LIBRARY.glob("ff_system_*.v")) - {LIBRARY / "ff_system_core.v", LIBRARY / "ff_system_link.v"})
    made = subprocess.run([args.iverilog, "-g2012", "-Wall", "-Wno-timescale", "-o", str(work / "sim.vvp"), "-s", "peripherals_tb",
                           str(HERE / "peripherals_tb.v"), str(HERE / "devices.v"), *map(str, blocks)], capture_output=True, text=True)
    messages = [line for line in (made.stdout + made.stderr).splitlines() if "ff_system" in line or "error" in line]
    if made.returncode or messages:
        raise SystemExit("\n".join(messages) or made.stderr)
    report(args, peripherals.cases(), "peripheral")


def report(args, cases, title):
    cases = [c for c in cases if args.only in c[0].name]

    def one(item):
        session, check = item
        try:
            result = session.run(args)
            check(session, *result) if isinstance(result, tuple) else check(result)
        except (AssertionError, subprocess.TimeoutExpired) as error:
            return f"FAIL {session.name}: {error}"
        return f"PASS {session.name}"
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(one, cases))
    print("\n".join(results))
    if failed := sum(r.startswith("FAIL") for r in results):
        raise SystemExit(f"{failed} of {len(results)} {title} cases failed")
    print(f"All {len(results)} {title} cases passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true", help="Simulate the system core and its loader")
    parser.add_argument("--joined", action="store_true", help="Simulate a system that shares its serial line with the analyzer")
    parser.add_argument("--peripherals", action="store_true", help="Test the library blocks on their bus")
    parser.add_argument("--gate", action="store_true", help="Build a complete small system for both boards")
    parser.add_argument("--c", action="store_true", help="Compile C programs with --cc and run them on the simulated CPU")
    parser.add_argument("--only", default="", help="Run only the cases whose name contains this text")
    parser.add_argument("--cli", type=Path, help="The fpgaflow executable for builds")
    parser.add_argument("--cc", help="This clang or GCC compiles for --c. Without --c, it rebuilds the checked-in test programs")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--jobs", type=int, default=8)
    args = parser.parse_args()
    args.work = args.work.resolve()
    if args.cli:
        args.cli = args.cli.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    if args.cc and not args.c:
        assemble(args)
    if args.peripherals:
        check_peripherals(args)
    if args.gate:
        check_gate(args)
    if args.rtl:
        report(args, rtl_cases(), "core")
    if args.joined:
        check_joined(args)
    if args.c:
        report(args, programs.cases(args, sys.modules[__name__]), "C program")


if __name__ == "__main__":
    main()
