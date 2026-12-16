"""Read one FFS1 packet from a raw file, pipe, or optional pySerial port."""
import argparse
import csv
from contextlib import nullcontext
from functools import reduce
from operator import xor
from pathlib import Path
import sys

def packet(stream):
    buf = bytearray()
    while chunk := stream.read(1):
        buf.extend(chunk)
        if len(buf) >= 267:
            if (buf.startswith(b"FFS1") and buf[5] < 2 and any(buf[6:10])
                    and reduce(xor, buf) == 0):
                return buf
            del buf[0]
    raise SystemExit("End of input or timeout before a valid 267-byte FFS1 frame.")

def demo_period(board):
    catalog = Path(__file__).resolve().parents[1] / "lib/boards.tsv"
    with catalog.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            if row["id"] == board and row["uart_tx"] != "-":
                return int(1e6 / float(row["mhz"]) + 0.5)
    raise SystemExit(f"{board} has no analyzer preset. Choose a board with a TX pin.")


def check_counter(capture, period):
    if capture[4] != 64 or capture[5] != 0:
        raise SystemExit("Expected trigger index 64 and no overrun.")
    if int.from_bytes(capture[6:10], "little") != period:
        raise SystemExit(f"Demo expects a declared period of {period} ps.")
    for index, sample in enumerate(capture[10:266]):
        expected = (0x10 + index) & 0xff
        if sample != expected:
            raise SystemExit(f"Sample {index} is 0x{sample:02X}, expected 0x{expected:02X}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", help="Serial port such as COM4 or /dev/ttyUSB0")
    source.add_argument("--raw", help="Binary UART recording, or - for stdin")
    parser.add_argument("--check-demo", metavar="BOARD",
                        help="Verify the unmodified analyzer counter and declared clock for this preset")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    period = demo_period(args.check_demo) if args.check_demo is not None else None
    if args.output.exists():
        parser.error("Choose a new output path before capturing")
    if args.port:
        try:
            import serial
        except ImportError:
            parser.error("Install pyserial or use a binary recording with --raw.")
        stream = serial.Serial(args.port, 115200, timeout=60)
        print("Listening. Arm the analyzer now.", flush=True)
    else:
        stream = nullcontext(sys.stdin.buffer) if args.raw == "-" else open(args.raw, "rb")
    with stream as f:
        capture = packet(f)
    with args.output.open("xb") as f:
        f.write(capture)
    print(f"Saved {args.output} with trigger at sample {capture[4]} and overrun {capture[5]}.")
    if period is not None:
        check_counter(capture, period)
        print(f"{args.check_demo} counter matches all 256 samples. Declared period {period} ps.")

if __name__ == "__main__":
    main()
