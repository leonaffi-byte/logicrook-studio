# SPDX-License-Identifier: MPL-2.0
"""Run with --yosys PATH. Add --full to repeat the published sweep."""
import argparse
from collections import Counter
import csv
import hashlib
import unittest
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'scripts'))
from open_xc4k import Mapping, build, constraints, encode, route, synthesize, target
from open_xc4k_decode import decode, extract, unframe
from open_xc4k_fabric import Fabric, database, frame_image
from open_xc4k_sweep import spread, sweep, RESULTS
from test_open_xc4k_modes import check_modes


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError as error:
        return str(error)
    raise AssertionError('invalid configuration accepted')


def check_driver(yosys):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        config = argparse.Namespace(device='XC5202-PC84', top='top', yosys=yosys,
                                    source=[RESULTS/'registered.v'], pcf=RESULTS/'registered.pcf',
                                    out=work/'registered')
        summary = build(config)
        assert summary['registers'] == summary['luts'] == 1 and summary['bytes'] == 5302
        image = (config.out/'design.bin').read_bytes()
        rejected(build, config)
        assert (config.out/'design.bin').read_bytes() == image
        fabric = Fabric(database(), config.device)
        pins = constraints(config.pcf.read_text(), fabric.info)
        module = synthesize(config, work)
        mapping = Mapping(fabric, module, pins)
        route(mapping)
        assert image == frame_image(fabric.height, fabric.payload(mapping.words))
        for at in (0, 3, 6, 20, 49, -37, -1):
            bad = bytearray(image)
            bad[at] ^= 1
            rejected(unframe, fabric, bad)
        # Rebuild CRC after mutation so semantic checks must detect the error.
        key, bel = next(iter(mapping.cells))
        tile = fabric.tiles[key][1]
        flips = [(key, tile['fields'][bel+'.'+field][0][0])
                 for field in ('LUT', 'CE_ENABLE', 'CLR_ENABLE', 'CK')]
        flips.append((key, tile['mux']['IMUX_CLB_CLK'][0][0]))
        pad, io = fabric.pad(pins['q'])
        flips.append((pad, fabric.tiles[pad][1]['fields'][io+'.T'][0][0]))
        flips.append(((fabric.w-1, 0), 2))
        for where, pos in flips:
            words = mapping.words.copy()
            words[where] ^= 1 << (abs(pos)-1)
            bad = frame_image(fabric.height, fabric.payload(words))
            unframe(fabric, bad)
            rejected(decode, fabric, bad, pins, module, mapping.cells)
        # Open a live source pass, and separately bridge two buffered drivers.
        words = mapping.words.copy()
        live = next(p for src, dst, p, both in tile['switches']
                    if not both and p and src.startswith('OMUX_BUF') and
                    ((words[key] >> (abs(p)-1) & 1) ^ (p < 0)))
        words[key] ^= 1 << (abs(live)-1)
        assert 'undriven' in rejected(decode, fabric, encode(fabric, words), pins, module, mapping.cells)
        words = mapping.words.copy()
        for src, dst, p, both in tile['switches']:
            if dst == 'CLB_M[0]' and not both and p:
                words[key] |= 1 << (abs(p)-1)
                if p < 0:
                    words[key] ^= 1 << (abs(p)-1)
        assert 'multiply driven' in rejected(decode, fabric, encode(fabric, words), pins, module, mapping.cells)
        config.source = [work/'top.v']
        config.pcf = work/'top.pcf'
        for i, (rtl, names) in enumerate([
                ('input a,b, output y); assign y=a & ~b;', 'a b y'),
                ('input a,en, inout io, output y); assign io=en?a:1\'bz; assign y=io;', 'a en io y'),
                ('input a,en, output y); assign y=en?a:1\'bz;', 'a en y'),
                ('input clk,d, output reg y); always @(posedge clk) y<=d;', 'clk d y'),
                ('input clk, output reg [2:0] y); always @(posedge clk) y<=y+1;', 'clk y[0] y[1] y[2]'),
                ('output y); assign y=1;', 'y'),
                ('input c,d,r, output reg y); always @(posedge c) if(r)y<=0;else y<=d;', 'c d r y')]):
            config.source[0].write_text('module top('+rtl+' endmodule\n')
            config.pcf.write_text(''.join(f'set_io {n} {p}\n' for n, p in
                                        zip(names.split(), ('P13', 'P38', 'P62', 'P4'))))
            config.out = work/f'case{i}'
            result = build(config)
            assert result['verified'] and result['tristates'] == (i in (1, 2))
        config.out = work/'refused'
        for part, pcf, rtl in [
                ('XC5202-PC84', 'set_io y P1', 'output y); assign y=1;'),
                ('XC5202-PC84', 'set_io y P3\nset_io y P4', 'output y); assign y=1;'),
                ('XC5202-PC84', '', 'output y); assign y=1;'),
                ('XC5202-PC84', 'set_io d P13\nset_io c P38\nset_io y P62',
                 'input d,c, output reg y); always @* if(c) y=d;'),
                ('XC5202-BG352', 'set_io y P3', 'output y); assign y=1;')]:
            config.source[0].write_text('module top('+rtl+' endmodule\n')
            config.pcf.write_text(pcf)
            result = subprocess.run([sys.executable, ROOT/'scripts/open_xc4k.py', '--device', part,
                                     '--pcf', config.pcf, '--source', config.source[0], '--top', 'top',
                                     '--yosys', yosys, '--out', config.out], capture_output=True)
            assert result.returncode == 1 and b'open_xc4k:' in result.stderr and not config.out.exists()


def check_xc3020_raw(image, site):
    """Independent XC3020 interior CLB check using Arisotura/xc3000 clb.js.

    The published map counts from the top left of the block. Stream bits
    run bottom to top and right to left. No generated tables in this check.
    """
    x, y = site
    assert 0 < x < 7 and 0 < y < 7
    assert len(image) == 1854 and image[:1] == b'\xff'

    def bit(col, row):
        frame = 36 + (6-x)*22 + 21-col
        pos = 40 + 75*frame + 1 + 13 + 8*(y-1) + 7-row
        return (image[pos//8] >> (7-pos%8)) & 1

    table = 0
    for row, order in [(6, (3, 2, 0, 1, 5, 4, 6, 7)), (7, (10, 11, 9, 8, 12, 13, 15, 14))]:
        for col, output in enumerate(order):
            table |= (1-bit(col, row)) << output
    assert table == 0x6666  # XOR of the first two LUT inputs
    assert bit(11, 7) == 0  # separate F/G mode
    assert bit(11, 5) == bit(12, 5) == 0  # Y register D = F
    assert bit(16, 4) == bit(19, 4) == 1  # Y output = QY
    assert bit(9, 4) == bit(17, 4) == bit(11, 4) == 0  # CE, reset, rising edge


def check_counters(yosys):
    db = database()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for part in ('XC2064-PC68', 'XC3020-PC68', 'XC3030A-PC68', 'XC4003-PC84',
                     'XC4002A-PC84', 'XC4003H-PG191', 'XC4003E-PC84', 'XCS05XL-PC84', 'XC5202-PC84',
                     'XC4002XL-PC84', 'XC4013XLA-BG256', 'XC40110XV-BG352'):
            pins = spread(db['parts'][part])
            pcf = work/'counter.pcf'
            ports = zip(('clk', 'y[0]', 'y[1]', 'y[2]', 'y[3]'), ('clk', 'a', 'en', 'q', 'b'))
            pcf.write_text(''.join(f'set_io {label} {pins[pad]}\n' for label, pad in ports))
            args = argparse.Namespace(device=part, top='top', yosys=yosys,
                                      source=[RESULTS/'counter.v'], pcf=pcf, out=work/part)
            result = build(args, db)
            assert result['registers'] == 4 and result['verified']
            if part.startswith(('XC4', 'XCS')):
                assert result['carry_bits'] == 4
            if part.startswith(('XC2', 'XC3', 'XC4013XLA', 'XC40110XV')):
                assert result['timing']['reason'] and result['estimated_mhz'] is None


def check_families(yosys):
    db = database()
    with (RESULTS/'sweep.csv').open() as stream:
        hashes = {row['part']: row['sha256'] for row in csv.DictReader(stream)}
    parts = ('XC2064-PC68', 'XC2018-PC68', 'XC3020-PC68', 'XC3030-PC68', 'XC3195A-PQ208',
             'XC4003-PC84', 'XC4002A-PC84', 'XC4003H-PG191', 'XC4003E-PC84', 'XCS05XL-PC84',
             'XC4002XL-PC84', 'XC4013XLA-BG256')
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        rtl = work/'pads.v'
        rtl.write_text("module top(input a,en,inout io,output y); assign io=en?a:1'bz; assign y=io; endmodule")
        for part in parts:
            config = argparse.Namespace(device=part, top='top', yosys=yosys, source=[RESULTS/'registered.v'],
                                        pcf=work/'test.pcf', out=work/part)
            pins = spread(db['parts'][part])
            config.pcf.write_text(''.join(f'set_io {name} {pin}\n' for name, pin in pins.items()))
            _, _, f = target(config, db)
            owned = {}
            for kind, tile in f.tiles.values():
                if kind in owned:
                    continue
                bits = Counter(abs(p)-1 for field, _ in [*tile['fields'].values(), *tile['mux'].values()]
                               for p in field)
                bits.update(abs(s[2])-1 for s in tile['switches'] if s[2])
                assert max(bits.values(), default=0) <= 1, kind
                owned[kind] = bits
            extra = f.extra if f.series3 or f.series4 else [(k, *v) for k, v in f.extra.items()]
            assert len(extra) == len({(neighbor, bit) for _, neighbor, bit, _ in extra})
            for _, neighbor, bit, _ in extra:
                assert bit not in owned[f.tiles[neighbor][0]], (part, neighbor, bit)
            module = synthesize(config, work)
            mapping = Mapping(f, module, pins)
            route(mapping)
            raw = encode(f, mapping.words)
            assert hashlib.sha256(raw).hexdigest() == hashes[part], part
            assert extract(f, unframe(f, raw)) == mapping.words
            decode(f, raw, pins, module, mapping.cells)
            bad = bytearray(raw)
            bad[3] ^= 1
            rejected(unframe, f, bad)
            key, bel = next(iter(mapping.cells))
            if part == 'XC3020-PC68':
                check_xc3020_raw(raw, key)
            corrupt = mapping.words.copy()
            pos = f.tiles[key][1]['fields'][bel+'.F'][0][0]
            corrupt[key] ^= 1 << (abs(pos)-1)
            assert 'LUT' in rejected(decode, f, encode(f, corrupt), pins, module, mapping.cells)
            config.source = [rtl]
            config.pcf.write_text(''.join(f'set_io {n} {pins[p]}\n' for n, p in
                                         zip(('a', 'en', 'io', 'y'), ('a', 'en', 'q', 'b'))))
            assert build(config)['tristates'] == 1


class Catalogue(unittest.TestCase):
    def test_consistency(self):
        db = database()
        with (ROOT/'lib/open_xc4k.tsv').open() as file:
            parts = list(csv.DictReader(file, delimiter='\t'))
        with (RESULTS/'sweep.csv').open() as file:
            sweep_parts = list(csv.DictReader(file))
        qualified = {p.split('-')[0]+'-'+suffix: p for p, info in db['parts'].items()
                     for suffix in info.get('orders', ())}
        self.assertEqual([*db['parts'], *qualified], [row['part'] for row in parts])
        hashes = {row['part']: row['sha256'] for row in sweep_parts}
        with (RESULTS/'orders.csv').open() as file:
            orders = list(csv.DictReader(file))
        self.assertEqual(orders, [dict(code=code, part=p, sha256=hashes[p]) for code, p in qualified.items()])
        self.assertEqual((len(hashes), len(orders)), (489, 1052))
        for part in ('XC4002XL-PC84', 'XC4013XLA-BG256', 'XC40250XV-BG432'):
            row = next(r for r in sweep_parts if r['part'] == part)
            info = db['parts'][part]
            cols, rows = info['size']
            # Independent dimensions from chip.rs, including two quarter
            # breaks and the centre padding on EX and XLA.
            self.assertEqual(int(row['frames']), 27+47*(cols-2)+52+4)
            height = 32+(rows-2)*(13 if info['family']=='xc4000xv' else 12)
            self.assertEqual(int(row['bytes']), (48+(height+5)*int(row['frames'])+7)//8+1)
        self.assertEqual(list(db['parts']), [row['part'] for row in sweep_parts])
        for row in sweep_parts:
            self.assertEqual(row['registers'], '1')
            pins = db['parts'][row['part']]['pins']
            self.assertEqual({pins[row[p]][4] for p in ('clk', 'a', 'b', 'en', 'rst', 'q')}, set('WENS'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--yosys', required=True)
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    Catalogue('test_consistency').test_consistency()
    check_driver(args.yosys)
    check_families(args.yosys)
    check_counters(args.yosys)
    check_modes(args.yosys, database())
    if args.full:
        sweep(args.yosys)
    print('open_xc4k checks passed')
