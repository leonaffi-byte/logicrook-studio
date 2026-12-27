# SPDX-License-Identifier: MPL-2.0
"""tools/machxo_jed.py leaves the output file alone when it refuses the input."""
from pathlib import Path
import subprocess
import sys

TOOL = Path(__file__).resolve().parents[1] / "tools" / "machxo_jed.py"


def run(*args):
    return subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args)], capture_output=True, text=True)


def test_secure_keeps_a_bitstream_that_it_refuses(tmp_path):
    bit = tmp_path / "design.bit"
    # no preamble at all, and a preamble with nothing after it
    for data in (b"not a bitstream", b"\xff\xff\xbd\xb3" + b"\xff" * 64):
        bit.write_bytes(data)
        assert run("--secure", bit).returncode != 0
        assert bit.read_bytes() == data


def test_a_flash_file_that_is_refused_keeps_the_old_output(tmp_path):
    bad, out = tmp_path / "bad", tmp_path / "out"
    bad.write_bytes(b"neither a bitstream nor a flash file")
    for args in (("--to-bit", bad, "012ba043", out), (bad, out)):
        out.write_bytes(b"earlier result")
        assert run(*args).returncode != 0
        assert out.read_bytes() == b"earlier result"
