"""Check the live analyzer core against an independent model of its serial protocol.

The frame format is implemented here on its own. Nothing is shared with the Rust client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "lib/debug/ff_live_scope.v"
BENCH = ROOT / "tests/virtual/live_scope_tb.v"
HASH = bytes.fromhex("0123456789abcdef")
IDENTIFY, CONFIGURE, ARM, STOP, NOW, STATUS = range(1, 7)
IDLE, ARMED, TRIGGERED, SENDING = range(4)
CODES = {"x": 0, "0": 1, "1": 2, "r": 3, "f": 4, "e": 5}
# The receiver drops a partial frame after 4096 bit times of silence.
GAP_BITS = 4200
# Trace line 0 is cycle 1, and probes pass two registers before they are stored.
LATENCY = 1 + 2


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


def frames(data):
    """Split device output strictly. The core must never emit anything else."""
    out = []
    while data:
        assert data[:2] == b"\xa5\x5a", data[:16].hex()
        size = int.from_bytes(data[3:5], "little")
        body, check = data[2:5 + size], data[5 + size:7 + size]
        assert len(check) == 2 and crc16(body).to_bytes(2, "little") == check, "device CRC"
        out.append((data[2], data[5:5 + size]))
        data = data[7 + size:]
    return out


def configure(pre, trigger):
    """trigger holds one letter per probe bit, bit 0 first."""
    codes = [CODES[c] for c in trigger] + [0] * (32 - len(trigger))
    packed = bytes(codes[i] | codes[i + 1] << 4 for i in range(0, 32, 2))
    return frame(CONFIGURE, pre.to_bytes(2, "little") + packed)


class Session:
    def __init__(self, name, width=8, depth_log2=8, cpb=8, period=83333, map_hash=HASH):
        self.name, self.width, self.depth_log2, self.cpb, self.period = name, width, depth_log2, cpb, period
        self.hash = map_hash
        self.depth = 1 << depth_log2
        self.script, self.expected = [], 0

    def send(self, data, reply=0):
        self.script += [f"0 {b}" for b in data]
        return self.wait(reply)

    def wait(self, reply):
        if reply:
            self.expected += reply
            self.script.append(f"2 {self.expected}")
        return self

    def idle(self, bits=GAP_BITS):
        self.script.append(f"1 {bits * self.cpb}")
        return self

    @property
    def capture_bytes(self):
        return 7 + 3 + self.depth * ((self.width + 7) // 8)

    def run(self, args):
        work = args.work / self.name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        (work / "host.txt").write_text("\n".join(self.script) + "\n")
        defines = dict(WIDTH=self.width, DEPTH_LOG2=self.depth_log2, CPB=self.cpb, PERIOD=self.period,
                       HASH=f"64'h{self.hash[::-1].hex()}")
        subprocess.run([args.iverilog, "-g2001", "-Wall", "-Wno-timescale", "-s", "live_scope_tb", "-o", "sim.vvp",
                        *[f"-D{k}={v}" for k, v in defines.items()], BENCH, CORE],
                       cwd=work, check=True, timeout=60)
        run = subprocess.run([args.vvp, "-n", "sim.vvp"], cwd=work, check=True, timeout=600,
                             text=True, stdout=subprocess.PIPE)
        lines = [line.split(None, 1) for line in run.stdout.splitlines() if line.strip()]
        errors = [value for key, value in lines if key == "E"]
        assert not errors, f"{self.name}: {errors[:3]}"
        data = bytes(int(value, 16) for key, value in lines if key == "D")
        (work / "device.bin").write_bytes(data)
        self.armed = [int(value) for key, value in lines if key == "A"]
        self.final = next(int(value) for key, value in lines if key == "F")
        self.trace = [int(line, 16) for line in (work / "trace.txt").read_text().split()]
        return frames(data)

    def predict(self, armed, pre, trigger, forced=False):
        """Samples of the first legal trigger after arming."""
        mask = (1 << self.width) - 1
        at = lambda i: self.trace[armed - LATENCY + i] & mask

        def hit(i):
            now, old = at(i), at(i - 1)
            for bit, letter in enumerate(trigger):
                a, b = old >> bit & 1, now >> bit & 1
                good = {"x": True, "0": not b, "1": b, "r": b and not a, "f": a and not b, "e": a != b}[letter]
                if not good or letter in "rfe" and i == 0:
                    return False
            return True
        index = next(i for i in range(pre, 200000) if hit(i))
        return [at(index - pre + k) for k in range(self.depth)]

    def samples(self, payload, pre, forced=False):
        size = (self.width + 7) // 8
        assert payload[:3] == pre.to_bytes(2, "little") + bytes([forced]), payload[:3].hex()
        assert len(payload) == 3 + self.depth * size
        return [int.from_bytes(payload[i:i + size], "little") for i in range(3, len(payload), size)]


def ack(kind, state, error=0):
    return 0x80 | kind, bytes([state, error])


def rtl_cases():
    cases = []

    def case(session):
        def add(check):
            cases.append((session, check))
            return check
        return add

    for width, depth_log2, cpb in [(1, 8, 8), (8, 10, 9), (9, 12, 8), (32, 8, 104)]:
        s = Session(f"identify_{width}", width, depth_log2, cpb, 40000 + width)
        s.send(frame(IDENTIFY), 22)

        @case(s)
        def check(s, got):
            assert got == [(0x81, bytes([1, s.width, s.depth_log2]) + s.period.to_bytes(4, "little") + HASH)]

    def capture(name, trigger, pre, **kw):
        s = Session(name, len(trigger), **kw)
        s.send(configure(pre, trigger), 9).send(frame(ARM), 9).wait(s.capture_bytes)

        @case(s)
        def check(s, got):
            assert got[:2] == [ack(CONFIGURE, IDLE), ack(ARM, ARMED)] and got[2][0] == 0x90 and len(got) == 3
            assert s.samples(got[2][1], pre) == s.predict(s.armed[0], pre, trigger)
            assert s.final == IDLE

    for letter in "x01rfe":
        capture(f"trigger_{letter}", letter + "x" * 7, 40)
        capture(f"trigger_{letter}_high_bit", letter + "1" + "x" * 6 + "1", 17)
        capture(f"trigger_{letter}_at_once", letter + "x" * 3, 0)
    capture("trigger_two_edges", "er", 100)
    capture("trigger_wide", "x" * 24 + "10110010", 5)
    for depth_log2 in (8, 10, 12):
        for pre in (0, (1 << depth_log2) - 1):
            capture(f"limits_{depth_log2}_{pre}", "r" + "x" * (31 if pre == 0 else 8), pre, depth_log2=depth_log2)
    capture("odd_divider", "xf" + "x" * 6, 3, cpb=13)

    # A trigger that never matches: the two slow bits and 30 noise bits cannot all be high at once here.
    never = "1" * 32
    s = Session("stop_then_arm", 32)
    s.send(configure(9, never), 9).send(frame(ARM), 9).send(frame(STATUS), 9).send(frame(ARM), 9)
    s.send(configure(1, "x" * 32), 9).send(frame(STOP), 9).send(frame(STATUS), 9)
    s.send(configure(4, "r" + "x" * 31), 9).send(frame(ARM), 9).wait(s.capture_bytes)

    @case(s)
    def check(s, got):
        assert got[:9] == [ack(CONFIGURE, IDLE), ack(ARM, ARMED), ack(STATUS, ARMED), ack(ARM, ARMED, 3),
                           ack(CONFIGURE, ARMED, 3), ack(STOP, IDLE), ack(STATUS, IDLE), ack(CONFIGURE, IDLE),
                           ack(ARM, ARMED)]
        assert s.samples(got[9][1], 4) == s.predict(s.armed[1], 4, "r" + "x" * 31)

    s = Session("trigger_now", 32)
    s.send(frame(NOW), 9).send(configure(200, never), 9).send(frame(ARM), 9).send(frame(NOW), 9).wait(s.capture_bytes)

    @case(s)
    def check(s, got):
        assert got[0] == ack(NOW, IDLE) and got[3] == ack(NOW, ARMED)
        window = s.samples(got[4][1], 200, forced=True)
        text = [value & 0xFFFFFFFF for value in s.trace]
        assert any(text[i:i + s.depth] == window for i in range(s.armed[0] - LATENCY, len(text) - s.depth))

    good = frame(STATUS)
    broken = good[:-1] + bytes([good[-1] ^ 1])
    s = Session("bad_crc")
    s.send(broken).send(good, 9)
    case(s)(lambda s, got: exactly(got, [ack(STATUS, IDLE)]))
    s = Session("truncated")
    s.send(configure(3, "x" * 8)[:11]).idle().send(good, 9)
    case(s)(lambda s, got: exactly(got, [ack(STATUS, IDLE)]))
    s = Session("noise")
    s.send(random.Random(7).randbytes(300) + b"\xa5\x5a\x06\xa5").idle().send(good, 9)
    case(s)(lambda s, got: exactly(got, [ack(STATUS, IDLE)]))
    s = Session("repeated_marker")
    s.send(b"\xa5" + good, 9)
    case(s)(lambda s, got: exactly(got, [ack(STATUS, IDLE)]))

    s = Session("rejected_values")
    s.send(frame(ARM), 9)  # nothing configured yet
    s.send(frame(STATUS, b"\x00"), 9).send(frame(CONFIGURE, bytes(17)), 9).send(frame(CONFIGURE, bytes(19)), 9)
    s.send(configure(256, "x" * 8), 9).send(frame(CONFIGURE, bytes([1, 0, 0x60]) + bytes(15)), 9)
    s.send(frame(ARM), 9).send(frame(0x20)).send(good, 9)

    @case(s)
    def check(s, got):
        exactly(got, [ack(ARM, IDLE, 2), ack(STATUS, IDLE, 1), ack(CONFIGURE, IDLE, 1), ack(CONFIGURE, IDLE, 1),
                      ack(CONFIGURE, IDLE, 2), ack(CONFIGURE, IDLE, 2), ack(ARM, IDLE, 2), ack(STATUS, IDLE)])

    # A damaged configuration must not be armed, and must not survive as a mixture of two.
    damaged = bytearray(configure(7, "r" + "x" * 7))
    damaged[8] ^= 4
    s = Session("damaged_configuration")
    s.send(configure(5, "f" + "x" * 7), 9).send(bytes(damaged)).send(frame(ARM), 9)
    case(s)(lambda s, got: exactly(got, [ack(CONFIGURE, IDLE), ack(ARM, IDLE, 2)]))

    s = Session("arm_while_sending")
    s.send(configure(0, "x" * 8), 9).send(frame(ARM), 9).idle(30).send(frame(ARM)).send(frame(STOP))
    s.wait(s.capture_bytes).send(good, 9)

    @case(s)
    def check(s, got):
        assert [kind for kind, _ in got] == [0x82, 0x83, 0x90, 0x86] and got[3] == ack(STATUS, IDLE)
        assert s.samples(got[2][1], 0) == s.predict(s.armed[0], 0, "x" * 8) and s.final == IDLE

    s = Session("two_captures", 12)
    first, second = "r" + "x" * 11, "xf" + "x" * 10
    s.send(configure(30, first), 9).send(frame(ARM), 9).wait(s.capture_bytes)
    s.send(configure(250, second), 9).send(frame(ARM), 9).wait(s.capture_bytes)
    s.send(frame(ARM), 9).wait(s.capture_bytes)  # the same trigger again

    @case(s)
    def check(s, got):
        assert s.samples(got[2][1], 30) == s.predict(s.armed[0], 30, first)
        assert s.samples(got[5][1], 250) == s.predict(s.armed[1], 250, second)
        assert s.samples(got[7][1], 250) == s.predict(s.armed[2], 250, second)
    return cases


def exactly(got, expected):
    assert got == expected, f"{got} != {expected}"


def check_rtl(args):
    def one(item):
        session, check = item
        try:
            check(session, session.run(args))
        except AssertionError as error:
            return f"FAIL {session.name}: {error}"
        return f"PASS {session.name}"
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(one, rtl_cases()))
    print("\n".join(results))
    if failed := sum(r.startswith("FAIL") for r in results):
        raise SystemExit(f"{failed} of {len(results)} core cases failed")
    print(f"All {len(results)} core cases passed")


def vcd_samples(text, period):
    """One dictionary of probe values per clock, and the sample with the trigger mark."""
    names, values, rows, scope, trigger, now = {}, {}, [], [], None, None
    for line in text.splitlines():
        word = line.split()
        if line.startswith("$scope"):
            scope.append(word[2])
        elif line.startswith("$upscope"):
            scope.pop()
        elif line.startswith("$var"):
            names[word[3]] = ".".join([*scope[1:], " ".join(word[4:-1])])
        elif line.startswith("#"):
            if now is not None:
                rows.append(dict(values))
            now = int(line[1:])
            assert now == len(rows) * period, line
        elif line[:1] in "01b":
            value, key = (line[1:].split() if line[0] == "b" else (line[0], line[1:]))
            values[names[key]] = int(value, 2)
            if names[key] == "trigger" and value == "1":
                trigger = len(rows)
    return rows, trigger


def check_cli(args):
    """Replays core output through the command line and decodes both file formats here."""
    probes = [("core.state", 6, 4, 3), ("core.valid", 0, 0, 1), ("data", 0, 7, 8)]
    scope_map = {"version": 1, "top": "demo", "clock": "clk", "period_ps": 83333, "depth": 256,
                 "probes": [{"name": n, "msb": m, "lsb": l} for n, m, l, _ in probes]}
    digest = hashlib.sha256(json.dumps(scope_map, separators=(",", ":")).encode()).digest()[:8]
    session = Session("command_line", 12, map_hash=digest)
    trigger = "xxxr" + "x" * 8
    session.send(frame(IDENTIFY), 22).send(configure(33, trigger), 9).send(frame(ARM), 9).wait(session.capture_bytes)
    got = session.run(args)
    samples = session.samples(got[3][1], 33)
    assert samples == session.predict(session.armed[0], 33, trigger)

    work = args.work / "command_line"
    raw = work / "device.bin"
    project = work / "my project"
    (project / ".scope").mkdir(parents=True)

    def run(out, code, project=project, raw=raw):
        command = [args.cli, "scope", "capture", project, "--raw", raw, "-o", out]
        result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        assert result.returncode == code, f"exit {result.returncode}: {result.stdout}"
        return result.stdout

    assert "probe map" in run(work / "a.ffs", 2)
    (project / ".scope" / f"{digest.hex()}.json").write_text(json.dumps(scope_map, indent=2))
    run(work / "a.ffs", 0)
    run(work / "a.vcd", 0)
    run(work / "a.vcd", 2)

    data = (work / "a.ffs").read_bytes()
    size = int.from_bytes(data[4:8], "little")
    assert data[:4] == b"FFS2" and json.loads(data[8:8 + size]) == scope_map
    assert data[8 + size:-2] == got[3][1] and crc16(data[:-2]).to_bytes(2, "little") == data[-2:]

    rows, marked = vcd_samples((work / "a.vcd").read_text(), 83333)
    assert len(rows) == 256 and marked == 33
    for row, sample in zip(rows, samples):
        assert row["core.state [6:4]"] == sample & 7 and row["core.valid"] == sample >> 3 & 1
        assert row["data [0:7]"] == sample >> 4
    # A recording without a capture, and a damaged one.
    (work / "short.bin").write_bytes(raw.read_bytes()[:60])
    run(work / "b.ffs", 1, raw=work / "short.bin")
    assert not (work / "b.ffs").exists()
    print("The command line decodes both file formats like the core sent them")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", action="store_true", help="Simulate the capture core")
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--cli", type=Path, help="Check the capture command of this fpgaflow executable")
    args = parser.parse_args()
    args.work = args.work.resolve()
    if not args.rtl and not args.cli:
        parser.error("choose --rtl or --cli")
    if args.rtl:
        check_rtl(args)
    if args.cli:
        args.cli = args.cli.resolve()
        check_cli(args)


if __name__ == "__main__":
    main()
