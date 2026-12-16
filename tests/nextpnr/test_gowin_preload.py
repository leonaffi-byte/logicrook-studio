"""Check the packer's start signal and database reuse without FPGA tools."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENTRY = Path(__file__).resolve().parents[2] / "gui/src/engine/gowin/preload.py"


class PackerStartup(unittest.TestCase):
    def test_preload_waits_for_route_and_loads_once(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            for name in ("fastcrc", "msgspec", "numpy"):
                (folder / (name + ".py")).touch()
            package = folder / "apycula"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "GW5A-25A.msgpack.xz").write_bytes(b"device")
            (package / "gowin_pack.py").write_text("""
from pathlib import Path
import sys
from types import SimpleNamespace
bslib = SimpleNamespace(write_bitstream=None, make_crc16_arc=lambda: None)


def load_chipdb(path):
    with Path("loads").open("ab") as stream:
        stream.write(b"+")
    return path.read_bytes()


def main():
    path = Path(__file__).with_name(sys.argv[2] + ".msgpack.xz")
    Path(sys.argv[4]).write_bytes(load_chipdb(path) + Path(sys.argv[5]).read_bytes())
""", encoding="utf8")
            entry = ENTRY.read_text(encoding="utf8") + "\nsys.exit(run_packer())"
            cmd = [sys.executable, "-I", "-S", "-B", "-c", entry,
                   temp, "-d", "GW5A-25A", "-o", "design.fs", "route.json"]
            (folder / "route.json").write_bytes(b"route")
            for signal in (b"", b"0", b"1"):
                with self.subTest(signal=signal):
                    result = subprocess.run(cmd, cwd=folder, input=signal, timeout=15, capture_output=True)
                    self.assertEqual(result.returncode, 0 if signal == b"1" else 1, result.stderr)
                    self.assertEqual((folder / "loads").read_bytes(), b"+")
                    (folder / "loads").unlink()
                    self.assertEqual((folder / "design.fs").exists(), signal == b"1")
            self.assertEqual((folder / "design.fs").read_bytes(), b"deviceroute")
            for die in ("GW1N-9C", "GW2A-18C", "GW5AST-138C", "GW5AT-60B"):
                with self.subTest(die=die):
                    (package / (die + ".msgpack.xz")).write_bytes(die.encode())
                    cmd[-4] = die
                    subprocess.run(cmd, cwd=folder, input=b"1", timeout=15, check=True)
                    self.assertEqual((folder / "design.fs").read_bytes(), die.encode() + b"route")
            for invalid in ("GW1N-2", "../GW1N-9C", "GW1N-9C/other"):
                with self.subTest(invalid=invalid):
                    cmd[-4] = invalid
                    result = subprocess.run(cmd, cwd=folder, input=b"1", timeout=15, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"ValueError", result.stderr)


def import_file(folder, module):
    import importlib.util
    spec = importlib.util.spec_from_file_location(module, folder / (module + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class FrameTests(unittest.TestCase):
    def test_checked_hash_cache_rejects_stale_source(self):
        import importlib.util
        import hashlib
        scripts = ENTRY.parents[4] / "scripts"
        sys.path.insert(0, str(scripts))
        try:
            builder = import_file(scripts, "build_gowin_packer")
        finally:
            sys.path.pop(0)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "probe.py"
            source.write_bytes(b"version = 1\n")
            hashes = builder.precompile(folder)
            [name] = hashes
            cache = (folder / name).read_bytes()
            self.assertEqual(hashlib.sha256(cache).hexdigest(), hashes[name])
            self.assertEqual(int.from_bytes(cache[4:8], "little"), 3)
            self.assertEqual(cache[8:16], importlib.util.source_hash(source.read_bytes()))
            source.write_bytes(b"version = 2\n")
            cmd = [sys.executable, "-I", "-S", "-B", "-c",
                   "import sys; sys.path.insert(0,sys.argv[1]); import probe; print(probe.version)", tmp]
            self.assertEqual(subprocess.check_output(cmd, timeout=15).strip(), b"2")

    def test_extra_sections_and_compression_use_original(self):
        from unittest.mock import Mock
        original = Mock(return_value="saved")
        write = import_file(ENTRY.parent, "preload").buffered_writer(original, None, None)
        for extra in [(True, {}, None, None, False), (False, {2: [3]}, None, None, False),
                      (False, {}, [], None, False), (False, {}, None, [1], False),
                      (False, {}, None, None, True)]:
            args = ("unused", None, [], [], *extra)
            self.assertEqual(write(*args), "saved")
            original.assert_called_once_with(*args)
            original.reset_mock()

    def test_plain_frames_preserve_padding_order_crc_and_line_endings(self):
        import os
        import random
        try:
            import numpy as np
        except ImportError:
            self.skipTest("accelerated packer requires NumPy")

        def crc(data):
            state = 0
            for byte in data:
                state ^= byte
                for _ in range(8):
                    state = (state >> 1) ^ (0xA001 if state & 1 else 0)
            return state

        def row(bits):
            return "".join(f"{b:08b}" for b in bits)

        write = import_file(ENTRY.parent, "preload").buffered_writer(None, np, crc)
        rng = random.Random(53)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "plain.fs"
            for width, height in [(i, 3) for i in range(1, 10)] + [(536, 1800)]:
                # The larger case crosses a batch boundary. Use noncontiguous data.
                data = np.frombuffer(rng.randbytes(width * height), dtype=np.uint8).reshape(width, height).T & 1
                header = [b"\xff", b"\xf0", b"\x00", b"\x06\x07", b"\xd2\xab", bytearray(b";\x00\x00\x00")]
                footer = [b"\xff", b"\x0a\x00\xbb\xef", b"\x02\x34"]
                write(target, data, header, footer, False, {})
                self.assertEqual(header[-1][2:], height.to_bytes(2, "big"))
                expected = ["//CheckSum: 0xBBEF", "//UserCode: 0x0000BBEF", *map(row, header)]
                seed = header[3] + header[-1]
                for bits in data:
                    payload = "1" * (-width % 8) + "".join(str(int(v)) for v in reversed(bits))
                    value = crc(seed + int(payload, 2).to_bytes(len(payload) // 8, "big"))
                    expected.append(payload + row(value.to_bytes(2, "little")) + "1" * 48)
                    seed = b"\xff" * 6
                expected.extend(map(row, footer))
                self.assertEqual(target.read_bytes(), (os.linesep.join(expected) + os.linesep).encode("ascii"))
