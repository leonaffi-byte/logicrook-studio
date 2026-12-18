"""Bus tests for the library peripherals, against simulated devices."""
import random
import shutil
import subprocess

GPIO, UART, SPI, I2C, PWM, LAMP = range(1, 7)
SLOTS = {"gpio": GPIO, "uart": UART, "spi": SPI, "i2c": I2C, "pwm": PWM, "lamp": LAMP}
# Bits of the watched vector, from its low end.
PINS = {"pins": (1, 8), "tx": (9, 1), "cs_n": (10, 1), "mosi": (11, 1), "sck": (12, 1), "sda": (13, 1), "scl": (14, 1),
        "leds": (15, 4), "pwm": (19, 3), "irq": (22, 6)}
OUT, IN, DIR, RISE, FALL, EVENTS = range(0, 24, 4)
DATA, STATUS, DIVIDER, IRQ_ON = range(0, 16, 4)
CONTROL = 8
COMMAND, I2C_STATUS, QUARTER = 4, 8, 12
PERIOD, WRAPPED = 0, 0x24
START, SEND, RECEIVE, ACK, STOP = 1, 2, 4, 8, 16
BUSY, ACKED, STUCK, DONE = 1, 2, 4, 8


class Bus:
    """Records operations, then runs them and returns the log."""

    def __init__(self, name):
        self.name, self.ops = name, []

    def op(self, kind, slot=0, address=0, lanes=0, data=0):
        self.ops.append(f"{kind:x} {slot:x} {address:x} {lanes:x} {data & 0xFFFFFFFF:x}")
        return self

    def write(self, slot, address, data, lanes=15):
        return self.op(0, slot, address, lanes, data)

    def read(self, slot, address):
        return self.op(1, slot, address, 15)

    def wait(self, clocks):
        return self.op(2, data=clocks)

    def line(self, byte, divider, stop=1):
        for bit in [0] + [byte >> i & 1 for i in range(8)] + [stop]:
            self.op(3, data=bit).wait(divider)
        return self.op(3, data=1)

    def drive(self, mask, value):
        return self.op(4, data=mask << 8 | value)

    def interrupt(self, slot):
        return self.op(8, slot)

    def run(self, args):
        work = args.work / "peripherals" / self.name
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        (work / "ops.txt").write_text("\n".join(self.ops) + "\n")
        done = subprocess.run([args.vvp, "-n", "../sim.vvp"], cwd=work, capture_output=True, text=True, timeout=600)
        (work / "log.txt").write_text(done.stdout + done.stderr)
        lines = [line.split() for line in done.stdout.splitlines()]
        errors = [" ".join(line) for line in lines if line and line[0] == "E"]
        assert done.returncode == 0 and not errors, "; ".join(errors[:3]) or done.stderr
        reads = [line[2] for line in lines if line[0] == "R"]
        assert not any("x" in r for r in reads), f"unknown data: {reads}"
        return Log([int(r, 16) for r in reads], [(int(line[1]), line[2]) for line in lines if line[0] == "C"],
                   [" ".join(line) for line in lines if line[0] in "IPU"])


class Log:
    def __init__(self, reads, changes, devices):
        self.reads, self.changes, self.devices = reads, changes, devices

    def wave(self, name, bit=0):
        """(clock, level) of every change of one pin, as characters."""
        low, _ = PINS[name]
        wave = []
        for clock, text in self.changes:
            level = text[len(text) - 1 - low - bit]
            if not wave or wave[-1][1] != level:
                wave.append((clock, level))
        return wave


def same(actual, expected):
    assert actual == expected, f"{actual} instead of {expected}"


def cases():
    out = []

    def case(bus):
        def add(check):
            out.append((bus, check))
            return check
        return add

    # ---- every block: reset values, byte lanes, unused addresses
    resets = {GPIO: [0] * 6, UART: [0x80000000, 0x11, 16, 0], SPI: [0, 0, 0x00080000], I2C: [0, 0, 0, 8],
              PWM: [255] + [0] * 8 + [1], LAMP: [0] * 6}  # a PWM period has passed by then
    bus = Bus("reset_and_unused")
    expected = []
    for slot, values in resets.items():
        for address in list(range(0, 0x28, 4)) + [0x40, 0x100, 0x800, 0xFFC]:
            bus.read(slot, address)
            index = address // 4
            expected.append(values[index] if index < len(values) else 0)

    @case(bus)
    def check(log, expected=expected):
        same(log.reads, expected)
        for name in ["pins", "leds"]:
            assert all(log.wave(name, bit)[0][1] == "0" for bit in range(PINS[name][1])), name

    wide = {GPIO: [(OUT, 0xFF), (DIR, 0xFF), (RISE, 0xFF), (FALL, 0xFF)], UART: [(DIVIDER, 0xFFFF), (IRQ_ON, 3)],
            SPI: [(CONTROL, 0xFFFF0007)], I2C: [(QUARTER, 0xFFFF)], PWM: [(PERIOD, 0xFF), (4, 0xFF), (8, 0xFF), (12, 0xFF)],
            LAMP: [(OUT, 0xF)]}
    bus = Bus("byte_lanes")
    expected = []
    source = random.Random(1)
    for slot, registers in wide.items():
        for address, mask in registers:
            value = mask & (0x5A5A5A5A | (0x00100010 if mask > 0xFF else 0))
            bus.write(slot, address, value)
            for lanes in [0, 1, 2, 4, 8, 5, 10, 15]:
                new = source.getrandbits(32) | 0x00100010
                bytes_ = sum(0xFF << 8 * i for i in range(4) if lanes >> i & 1)
                value = value & ~bytes_ | new & bytes_ & mask
                bus.write(slot, address, new, lanes).read(slot, address)
                expected.append(value)
            bus.write(slot, address + 0x40, 0xFFFFFFFF).read(slot, address)
            expected.append(value)

    @case(bus)
    def check(log, expected=expected):
        same([hex(v) for v in log.reads], [hex(v) for v in expected])

    # ---- GPIO
    bus = Bus("gpio_directions").drive(0xF0, 0xA0).wait(4).read(GPIO, IN).write(GPIO, OUT, 0x05).read(GPIO, IN)
    bus.write(GPIO, DIR, 0x0F).wait(4).read(GPIO, IN).write(GPIO, OUT, 0x0A).wait(4).read(GPIO, IN)
    bus.drive(0, 0).write(GPIO, DIR, 0xFF).write(GPIO, OUT, 0xC3).wait(4).read(GPIO, IN)
    bus.write(LAMP, OUT, 0x9).wait(4).read(LAMP, IN)

    @case(bus)
    def check(log):
        same(log.reads, [0xA0, 0xA0, 0xA5, 0xAA, 0xC3, 0x9])
        same([log.wave("leds", bit)[-1][1] for bit in range(4)], ["1", "0", "0", "1"])

    bus = Bus("gpio_events").drive(0xFF, 0x02).wait(5).read(GPIO, EVENTS).write(GPIO, RISE, 1).write(GPIO, FALL, 2)
    bus.read(GPIO, EVENTS).drive(0xFF, 0x0D).interrupt(GPIO).read(GPIO, EVENTS)
    bus.write(GPIO, EVENTS, 1).read(GPIO, EVENTS).write(GPIO, EVENTS, 2).wait(3).read(GPIO, EVENTS)
    bus.drive(0xFF, 0x0F).wait(6).read(GPIO, EVENTS).op(9, data=8).wait(8).read(GPIO, EVENTS)

    @case(bus)
    def check(log):
        same(log.reads, [0, 0, 3, 2, 0, 0, 0])
        same([level for _, level in log.wave("irq", GPIO - 1)], ["0", "1", "0"])

    # ---- UART
    for divider in [16, 37]:
        text = b"Az\x00\xff\x55"
        bus = Bus(f"uart_both_ways_{divider}").write(UART, DIVIDER, divider).op(5, data=1 << 16 | divider)
        bus.write(UART, IRQ_ON, 1)
        for byte in text:
            bus.write(UART, DATA, byte).interrupt(UART).read(UART, STATUS).read(UART, DATA).read(UART, DATA).wait(3)

        @case(bus)
        def check(log, text=text):
            same([line for line in log.devices if line[0] == "U"], [f"U {b:02x} 1" for b in text])
            same(log.reads[1::3], [b ^ 0x20 for b in text])
            same(log.reads[2::3], [0x80000000] * len(text))
            assert all(r & 2 for r in log.reads[0::3])
            same(sum(level == "1" for _, level in log.wave("irq", UART - 1)), len(text))

    bus = Bus("uart_buffers").write(UART, IRQ_ON, 2).wait(3)
    for byte in b"QRS":
        bus.interrupt(UART).write(UART, DATA, byte).wait(4)
    bus.read(UART, STATUS).wait(16 * 35).read(UART, STATUS).write(UART, IRQ_ON, 0)
    for byte in range(10):
        bus.line(byte + 0x30, 16)
    bus.wait(20).read(UART, STATUS)
    for _ in range(9):
        bus.read(UART, DATA)
    bus.read(UART, STATUS).write(UART, STATUS, 4).read(UART, STATUS)

    @case(bus)
    def check(log):
        same(log.devices, ["U 51 1", "U 52 1", "U 53 1"])
        same(log.reads, [0x0, 0x11, 0x17] + list(range(0x30, 0x38)) + [0x80000000, 0x15, 0x11])

    bus = Bus("uart_bad_frame").line(0x41, 16, stop=0).wait(40).read(UART, STATUS).read(UART, DATA)
    bus.write(UART, STATUS, 8).read(UART, STATUS).op(3, data=0).wait(5).op(3, data=1).wait(400).read(UART, STATUS)
    bus.line(0x42, 16).wait(20).read(UART, DATA)

    @case(bus)
    def check(log):
        same(log.reads, [0x19, 0x80000000, 0x11, 0x11, 0x42])

    # ---- SPI
    for mode in range(4):
        for half in [4, 9]:
            data = [0xA5, 0x01, 0x80, 0xFE]
            bus = Bus(f"spi_mode{mode}_{half}").op(6, data=mode).write(SPI, CONTROL, half << 16 | mode).wait(12)
            bus.write(SPI, CONTROL, half << 16 | 4 | mode).wait(12)
            for byte in data:
                bus.write(SPI, DATA, byte).read(SPI, STATUS).interrupt(SPI).read(SPI, STATUS).read(SPI, DATA)
                bus.write(SPI, STATUS, 2).read(SPI, STATUS)
            bus.wait(half).write(SPI, CONTROL, half << 16 | mode).wait(4)

            @case(bus)
            def check(log, data=data, half=half, mode=mode):
                same(log.devices, [f"P {b:02x}" for b in data])
                same(log.reads[0::4], [1] * 4)
                same(log.reads[1::4], [2] * 4)
                same(log.reads[2::4], [0x3C] + [b ^ 0xFF for b in data[:-1]])
                same(log.reads[3::4], [0] * 4)
                clock = log.wave("sck")
                selected = log.wave("cs_n")
                same([level for _, level in selected][-3:], ["1", "0", "1"])
                edges = [t for t, _ in clock if selected[-2][0] < t < selected[-1][0]]
                same(len(edges), 64)
                same({b - a for i, (a, b) in enumerate(zip(edges, edges[1:])) if i % 16 != 15}, {half})
                same(clock[-1][1], str(mode >> 1))

    bus = Bus("spi_busy_write_is_ignored").write(SPI, CONTROL, 8 << 16 | 4).wait(5)
    bus.write(SPI, DATA, 0x12).write(SPI, DATA, 0xFF).interrupt(SPI).wait(300).read(SPI, DATA)

    @case(bus)
    def check(log):
        same((log.devices, log.reads), (["P 12"], [0x3C]))

    # ---- I2C
    def command(bus, bits, data=None):
        if data is not None:
            bus.write(I2C, DATA, data)
        return bus.write(I2C, COMMAND, bits).interrupt(I2C).read(I2C, I2C_STATUS)

    def transfer(bus):
        command(bus, START | SEND, 0xA0)
        for i, byte in enumerate([0x10, 0xDE, 0xAD]):
            command(bus, SEND | (STOP if i == 2 else 0), byte)
        command(bus, START | SEND, 0xA0)
        command(bus, SEND, 0x10)
        command(bus, START | SEND, 0xA1)
        for last in [False, False, True]:
            command(bus, RECEIVE | (STOP if last else ACK)).read(I2C, DATA)
        return bus

    wanted = (["I start", "I address a0", "I write 10", "I write de", "I write ad", "I stop", "I start", "I address a0",
               "I write 10", "I start", "I address a1", "I last", "I stop"], [0xDE, 0xAD, 0x12 ^ 0xC3])
    for name, quarter, stretch in [("plain", 8, 0), ("slow", 31, 0), ("fastest", 4, 0), ("stretched", 8, 900)]:
        bus = transfer(Bus(f"i2c_{name}").op(7, data=stretch).write(I2C, QUARTER, quarter))

        @case(bus)
        def check(log, quarter=quarter, stretch=stretch):
            same(log.devices, wanted[0])
            same(log.reads[8::2], wanted[1])
            same(log.reads[:7], [ACKED | DONE] * 7)
            clock = log.wave("scl")[1:]
            highs = [b[0] - a[0] for a, b in zip(clock, clock[1:]) if a[1] == "1"]
            lows = [b[0] - a[0] for a, b in zip(clock, clock[1:]) if a[1] == "0"]
            assert min(highs) >= 2 * quarter and min(lows) >= 2 * quarter, (min(highs), min(lows))
            assert (max(lows) >= 900) == (stretch > 0), max(lows)

    bus = Bus("i2c_no_device")
    command(bus, START | SEND | STOP, 0x42)
    command(transfer(bus), START | SEND | STOP, 0xA0)

    @case(bus)
    def check(log):
        same(log.devices, ["I start", "I address 42", "I stop"] + wanted[0] + ["I start", "I address a0", "I stop"])
        same((log.reads[0], log.reads[-1]), (DONE, ACKED | DONE))

    bus = Bus("i2c_stuck_clock").write(I2C, DATA, 0xA0).op(7, data=1 << 16).write(I2C, COMMAND, START | SEND)
    bus.read(I2C, I2C_STATUS).interrupt(I2C).read(I2C, I2C_STATUS).op(7).wait(50)
    command(transfer(bus), START | SEND | STOP, 0xA0)

    @case(bus)
    def check(log):
        same(log.reads[:2], [BUSY, STUCK | DONE])
        same(log.reads[-1], ACKED | DONE)
        assert log.devices[-16:-3] == wanted[0], log.devices

    # ---- PWM
    bus = Bus("pwm_levels").write(PWM, PERIOD, 100).write(PWM, 8, 50).write(PWM, 12, 100).wait(450)

    @case(bus)
    def check(log):
        same([level for _, level in log.wave("pwm", 0)], ["0"])
        half = log.wave("pwm", 1)
        spans = {(a[1], b[0] - a[0]) for a, b in zip(half[2:], half[3:])}
        same(spans, {("0", 50), ("1", 50)})
        same([level for _, level in log.wave("pwm", 2)], ["0", "1"])

    bus = Bus("pwm_changes_without_glitch").write(PWM, PERIOD, 40).write(PWM, 4, 10).wait(300)
    for i in range(60):
        bus.write(PWM, 4, 30 if i % 2 == 0 else 10).wait(40 + i)

    @case(bus)
    def check(log):
        wave = log.wave("pwm", 0)[3:]
        rises = [t for t, level in wave if level == "1"]
        assert len(rises) > 100
        same({b - a for a, b in zip(rises, rises[1:])}, {40})
        highs = {b[0] - a[0] for a, b in zip(wave, wave[1:]) if a[1] == "1"}
        same(highs, {10, 30})

    bus = Bus("pwm_interrupt").write(PWM, PERIOD, 64).write(PWM, WRAPPED, 1)
    for _ in range(4):
        bus.interrupt(PWM).read(PWM, WRAPPED).write(PWM, WRAPPED, 1).read(PWM, WRAPPED)

    @case(bus)
    def check(log):
        same(log.reads, [1, 0] * 4)
        rises = [t for t, level in log.wave("irq", PWM - 1) if level == "1"]
        same({b - a for a, b in zip(rises[-3:], rises[-2:])}, {64})
    return out
