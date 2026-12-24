# SPDX-License-Identifier: MPL-2.0
"""Bounded density experiment. Use --driver for an older standalone checkout."""
import argparse
import csv
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from time import perf_counter

from open_xc4k_fabric import database
from open_xc4k_sweep import spread


def design(kind, width):
    rng = random.Random(42)
    if kind == 'shift':
        expr = '{s['+str(width-2)+':0],a}'
    elif kind == 'counter':
        expr = "s+1'b1"
    else:
        # Cycle through every bit. Pick two distinct nonlinear taps per bit.
        terms = []
        for i in range(width):
            j, k = rng.sample([n for n in range(width) if n != (i+1) % width], 2)
            terms.append(f's[{(i+1)%width}] ^ (s[{j}] & s[{k}])')
        expr = '{'+','.join(reversed(terms))+'}'
    return (f'module top(input clk,a,output q); reg [{width-1}:0] s; '
            f'always @(posedge clk) s<={expr}; assign q=s[{width-1}]; endmodule\n')


def measure(args, part, kind, width, pins):
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work/'d.v').write_text(design(kind, width), encoding='ascii')
        (work/'p.pcf').write_text(''.join(f'set_io {n} {pins[n]}\n' for n in ('clk','a','q')))
        start = perf_counter()
        row = [part, kind, width]
        try:
            result = subprocess.run([sys.executable, args.driver, '--device', part, '--top', 'top',
                '--source', work/'d.v', '--pcf', work/'p.pcf', '--yosys', args.yosys, '--out', work/'out'],
                capture_output=True, text=True, timeout=args.timeout)
            if result.returncode:
                status = result.stderr.strip().splitlines()[-1]
                return row+[status, round(perf_counter()-start, 3), '', '', '', '']
            summary = json.loads((work/'out'/'summary.json').read_bytes())
            assert summary['verified'] and summary['registers'] == width
            return row+['pass', round(perf_counter()-start, 3), summary['luts'], summary['pips'],
                        summary['routing_s'], summary['sha256']]
        except subprocess.TimeoutExpired:
            return row+['timeout', args.timeout, '', '', '', '']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--driver', type=Path, default=Path(__file__).with_name('open_xc4k.py'))
    parser.add_argument('--yosys', required=True)
    parser.add_argument('--timeout', type=int, default=20)
    parser.add_argument('--csv', type=Path, required=True)
    args = parser.parse_args()
    db = database()
    with args.csv.open('w', newline='', encoding='ascii') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['part','kind','width','status','wall_s','luts','pips','routing_s','sha256'])
        for part, limit in [('XC4005E-PC84',392), ('XCS10XL-PC84',392),
                            ('XC5206-PC84',784), ('XC3042-PC84',144)]:
            for kind in ('shift','counter','random'):
                widths = [8, 16, 32, 64, 96, 128, 144, 196, 256, 392, 512, 784]
                if kind == 'counter' and limit == 392:
                    widths.insert(widths.index(392), 336)
                for width in widths:
                    if width > limit:
                        break
                    row = measure(args, part, kind, width, spread(db['parts'][part]))
                    writer.writerow(row)
                    f.flush()
                    if row[3] != 'pass':
                        break
