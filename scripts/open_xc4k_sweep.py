# SPDX-License-Identifier: MPL-2.0
"""Build and prove every model/package or exact order code independently."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import tempfile
from open_xc4k import build, database

RESULTS = Path(__file__).resolve().parents[1] / 'results' / 'open-xc4k'


def spread(info):
    w, h = info['size']
    pins = {}
    for name, side, target in [('clk', 'W', h-2), ('a', 'S', w//3), ('b', 'E', h//2),
                               ('en', 'N', w//3), ('rst', 'W', h//3), ('q', 'N', 2*w//3)]:
        candidates = [(abs(int(io[5:].split('_')[0])-target), pin)
                      for pin, io in info['pins'].items()
                      if io.startswith('IOB_'+side) and pin not in pins.values()]
        pins[name] = min(candidates)[1]
    return pins


def sweep(yosys, write=False, orders=False):
    db = database()

    targets = ({part.split('-')[0]+'-'+suffix: part for part, info in db['parts'].items()
                for suffix in info.get('orders', [])} if orders else {p: p for p in db['parts']})

    def one(code):
        part = targets[code]
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            pcf = directory/'pins.pcf'
            pins = spread(db['parts'][part])
            pcf.write_text(''.join(f'set_io {n} {p}\n' for n, p in pins.items()), encoding='ascii')
            args = argparse.Namespace(device=code, top='top', source=[RESULTS/'registered.v'],
                                      pcf=pcf, yosys=yosys, out=directory/'out')
            try:
                summary = build(args, db)
            except ValueError as error:
                print(code, error, flush=True)
                return None
            print(code, summary['total_s'], summary['routing_s'], summary['pips'], flush=True)
            if orders:
                assert summary['part'] == code and summary['device_package'] == part
                return dict(code=code, part=part, sha256=summary['sha256'])
            return dict(part=part, **pins, **{k: summary[k] for k in
                        ('luts', 'registers', 'pips', 'frames', 'bytes', 'sha256')})

    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(one, targets))
    if None in rows:
        raise ValueError(f'{rows.count(None)} builds failed')
    if orders:
        with (RESULTS/'sweep.csv').open(encoding='ascii') as f:
            pairs = {r['part']: r['sha256'] for r in csv.DictReader(f)}
        for row in rows:
            if pairs.get(row['part']) != row['sha256']:
                raise ValueError(f"{row['code']} differs from {row['part']}")
    path = RESULTS/('orders.csv' if orders else 'sweep.csv')
    if write:
        with path.open('w', newline='', encoding='ascii') as f:
            writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
    else:
        with path.open(encoding='ascii') as f:
            expected = list(csv.DictReader(f))
        if expected != [{k: str(v) for k, v in row.items()} for row in rows]:
            raise ValueError('sweep differs from published results')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--yosys', required=True)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--orders', action='store_true')
    args = parser.parse_args()
    sweep(args.yosys, args.write, args.orders)
