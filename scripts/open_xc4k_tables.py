# SPDX-License-Identifier: MPL-2.0
"""Compile the pinned 0BSD Project Combine text exports. No runtime downloads."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re

REV = '234343d23e737e57f2727630e19008b509d7d522'
SOURCES = {
    'xc4000ex': '5f3634e637ff756cd00c365037be52863c0934f5e87f0ce990eab31afa48967e',
    'xc4000xla': '66e39fbfe06348162e3013f70e7fdcc6d8172912b366dcbde3228c3c9edf0088',
    'xc4000xv': '3ffdb295e7dc56835574f9e78c6f01e157f64a236f50a1f060852b5707122511',
    'xc4000': '7658007deb03946b3704ae9831cb31477b074b8462f0038f5e87c1484a7659f6',
    'xc4000a': 'b1ae03b2c3c32f580ce1cdb58acccb02feecc582365d97de3b9d697a8a9c87e7',
    'xc4000h': '80315dfa9f2c96cf3d72b630d7dcb0aafa2a445485777c9e70412bddc1bee377',
    'spartanxl': '6c45b2b313a5cdddf05b9a5d54c77f723eb3609a0034c3a117b51c2aafd3e3c3',
    'xc4000e': '12b51f5dda6c79be131b2b6d70d178b51e7aa5339b1ea6196bfb56b471a7ea84',
    'xc3000': '192709cf31fbf3d7ac56d79e6c8d3d2a808a0e1bcdcac35870f630542382976c',
    'xc3000a': 'a5d1356b7eff04192018c24810d29cc0fd5da93be99eaa395601d997f751b744'}
SHA2 = '8fa322e3e41011279ccf0deded1e33c26f9e679ba003844368d436cd8ead22e1'
SHA = 'cb4efdba140318a670c07d4290249a2b7c48ac3d9ec9a326a2416b6a5e001a72'
URL = f'https://raw.githubusercontent.com/prjunnamed/prjcombine/{REV}/databases/xc5200.txt'
LIB = Path(__file__).resolve().parents[1] / 'lib'


def blocks(text, kind, depth=0):
    indent = '\t' * depth
    return re.findall(rf'^{indent}{kind} (\S+) \{{\n(.*?)^{indent}\}}', text, re.M | re.S)


def parse_tile(name, body, four=False):
    if name in ('CLKQ', 'CLKQC'):
        # Fixed clock fanout has a switchbox but no configuration rectangle.
        rect, w, h = None, 0, 0
    else:
        rect, w, h = re.search(r'bitrect (\w+): Vertical \(rev (\d+), rev (\d+)\)', body).groups()
        w, h = int(w), int(h)
    fields, muxes, pins, switches = {}, {}, {}, []
    extra = []
    body = body.replace('CELL.', '')

    def bits(spec):
        # dump.rs prints the most significant bit first. Signed, one-based
        # offsets make inversion explicit even for bit zero.
        result = []
        for inv, plane, x, y in re.findall(r'(!?)(\w+)\[(\d+)\]\[(\d+)\]', spec):
            if four and plane != rect:
                coord = (plane, int(x), int(y))
                if coord not in extra:
                    extra.append(coord)
                result.append((w*h+1+extra.index(coord)) * (-1 if inv else 1))
                continue
            if plane in ('MAIN_E', 'MAIN_N'):
                extra.append((int(x), int(y)))
                result.append(w*h+len(extra))
                continue
            if plane != rect:
                assert name in ('LLV_W', 'LLV_E') and plane == 'MAIN'
                continue  # split control belongs to the adjacent IO tile
            index = int(x) * h + int(y) + 1
            assert index <= w * h and int(y) < h
            result.append(-index if inv else index)
        return result

    def selections(text):
        for key, spec, choices in re.findall(
                r'(?:mux|attribute) (\S+) @([^\n;{]+?)(?:;| \{\n(.*?)\})', text, re.S):
            positions = bits(spec)
            values = {k: int(v, 2) for k, v in re.findall(r'(\S+) = 0b([01]+),', choices)}
            assert positions and all(v < 1 << len(positions) for v in values.values())
            yield key, [positions, values]

    for bel, data in blocks(body, 'bel', 3):
        for key, field in selections(data):
            fields[f'{bel}.{key}'] = field
        for key, wire, inv in re.findall(r'(?:input|output) (\w+) = \^?([^ ;]+)(?: @([^;]+))?;', data):
            pins[f'{bel}.{key}'] = wire
            if inv:
                fields[f'{bel}.{key}'] = [bits(inv), {}]
    for _, data in blocks(body, 'switchbox', 3):
        muxes.update(selections(data))
        for dst, src in re.findall(r'mux (\S+) = (\S+);', data):
            switches.append([src, dst, 0, False])
        for dst, src, spec in re.findall(r'proginv (\S+) = (\S+) @([^;]+);', data):
            fields[dst+'.INV'] = [bits(spec), {}]
            switches.append([src, dst, 0, False])
        for kind, dst, src, spec in re.findall(r'(permabuf|progbuf|bipass|pass) (\S+) = ([^ ;]+)(?: @([^;]+))?;', data):
            pos = bits(spec)
            if spec and not pos:
                # LLV_* split bit is in the MAIN rectangle of the north cell.
                switches.append([src, dst, 0, True, int(re.search(r'\[(\d+)\]', spec)[1])])
            else:
                switches.append([src, dst, pos[0] if pos else 0, kind == 'bipass'])
    if four:
        for bel in ('BUFG_H', 'BUFG_V'):
            if bel+'.I' in pins:
                switches.append([pins[bel+'.I'], pins[bel+'.O'], 0, False])
        for bel in ('IO[0]', 'IO[1]'):
            if bel+'.O1' in pins:
                # Fast-clock pads dedicate I1 to CLKIN. I2 remains a pad input.
                pins[bel+'.I'] = pins[bel+'.I1' if bel+'.I1' in pins else bel+'.I2']
                pins[bel+'.O'] = pins[bel+'.O1']
    bidi = re.findall(r'bidi [WN] (\S+) @(!?\w+)\[(\d+)\]\[(\d+)\];', body)
    return dict(w=w, h=h, fields=fields, pins=pins, mux=muxes, switches=switches,
                extra=extra, bidi=bidi)


def compile_db(raw, classic=False, family=None):
    url = URL.replace('xc5200', 'xc2000') if classic else URL
    digest = SHA2 if classic else SHA
    if family:
        digest, url = SOURCES[family], URL.replace('xc5200', family)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f'expected {url} ({digest})')
    text = raw.decode()
    chips = {k: [int(re.search(key + r' (\d+);', b)[1]) for key in ('columns', 'rows')]
             for k, b in blocks(text, 'chip')}
    small = {k: 'small;' in b for k, b in blocks(text, 'chip')}
    splits = {k: [[int(x) for x in re.findall(r'\d+', line)]
                  for line in re.findall(r'(?:cols|rows)_bidi ([^;]+);', b)]
              for k, b in blocks(text, 'chip')}
    large = {k for k, b in blocks(text, 'chip') if 'buff_large;' in b}
    bonds = {k: dict(re.findall(r'pin (\w+) = (IOB_\w+);', b)) for k, b in blocks(text, 'bond')}
    parts = {}
    for dev, body in blocks(text, 'device'):
        chip = re.search(r'chip (\w+);', body)[1]
        size = chips[chip]
        for pkg, bond in re.findall(r'bond (\w+) = (\w+);', body):
            speeds = re.findall(rf'combo {pkg} -(\d+);', body)
            parts[f'{dev}-{pkg}'.upper()] = dict(size=size, pins=bonds[bond], speeds=speeds,
                                                 splits=splits[chip], small=small[chip],
                                                 family=family or ('xc2000' if classic else 'xc5200'))
            if chip in large:
                parts[f'{dev}-{pkg}'.upper()]['buff_large'] = True
    four = family is not None and not family.startswith('xc3')
    tiles = {k: parse_tile(k, b, four) for k, b in blocks(text, 'tile_class', 2)
             if 'bitrect ' in b}
    regions = dict(re.findall(r'wire (\S+): regional (\w+);', text))
    links = {k: dict(re.findall(r'(?:pass|reflect) (\S+) = (\S+);', b))
             for k, b in blocks(text, 'connector_class', 2)}
    if four:
        for k, body in blocks(text, 'tile_class', 2):
            if k in ('CLKQ', 'CLKQC') and 'permabuf ' in body:
                tiles[k] = parse_tile(k, body, True)
        assert len(links) == 10 and parts
        return dict(parts=parts, tiles=tiles, links=links, regions=regions, url=url, sha256=digest)
    if family:
        assert len(tiles) == 41 and len(links) == 4
        assert sum(len(t['switches']) for t in tiles.values()) == len(
            re.findall(r'^\t{4}(?:proginv|progbuf|pass|bipass|permabuf|mux \S+ = )', text, re.M))
        return dict(parts=parts, tiles=tiles, links=links, regions=regions, url=url, sha256=digest)
    if classic:
        assert len(parts) == 15 and len(tiles) == 19 and len(links) == 4
        assert sum(len(t['mux']) for t in tiles.values()) == 123
        assert sum(len(t['switches']) for t in tiles.values()) == 960
        return dict(parts=parts, tiles=tiles, links=links, regions=regions, url=url, sha256=digest)
    assert len(parts) == 37 and len(tiles) == 15 and len(links) == 8
    assert sum(len(t['mux']) for t in tiles.values()) == 110
    assert sum(len(t['switches']) for t in tiles.values()) == 813
    return dict(parts=parts, tiles=tiles, links=links, regions=regions, url=URL, sha256=SHA)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database_dir', type=Path)
    args = parser.parse_args()

    def source(family):
        return (args.database_dir/(family+'.txt')).read_bytes()

    db = compile_db(source('xc5200'))
    classic = compile_db(source('xc2000'), True)
    db['parts'].update(classic.pop('parts'))
    db['xc2000'] = classic
    for family in SOURCES:
        data = compile_db(source(family), family=family)
        db['parts'].update(data.pop('parts'))
        db[family] = data
    # Intersect the manufacturer availability matrices with known bonds
    # and speed combinations. Never infer a temperature from speed alone.
    availability = LIB.parent/'results'/'open-xc4k'/'availability.tsv'
    with availability.open(encoding='ascii') as stream:
        for row in csv.DictReader(stream, delimiter='\t'):
            for suffix, column in [('C', 'commercial'), ('I', 'industrial')]:
                for package in row[column].split(','):
                    info = db['parts'].get(row['device']+'-'+package)
                    if info and row['speed'] in info['speeds']:
                        info.setdefault('orders', []).append(row['speed']+package+suffix)
    rows = ['family\tdevice\tpart\tpackage\tluts\tios\tspeeds']
    qualified = []
    for part, info in db['parts'].items():
        device, package = part.split('-')
        w, h = info['size']
        family = info['family'].upper()
        count = ((w-2)*(h-2)*4 if family == 'XC5200' else
                 (w-2)*(h-2)*2 if family.startswith('XC4') or family == 'SPARTANXL' else w*h)
        rows.append('\t'.join([family, device, part, package, str(count),
                               str(len(info['pins'])), ','.join(info['speeds'])]))
        for suffix in info.get('orders', ()):
            speed = suffix[:-len(package)-1]
            qualified.append('\t'.join([family, device, device+'-'+suffix, package, str(count),
                                         str(len(info['pins'])), speed]))
    rows.extend(qualified)
    (LIB / 'open_xc4k.tsv').write_text('\n'.join(rows)+'\n', encoding='ascii', newline='\n')
    with (LIB / 'open_xc4k.json.gz').open('wb') as out:
        with gzip.GzipFile(filename='', fileobj=out, mode='wb', mtime=0) as gz:
            # One entry per line lets a single build skip unrelated databases.
            groups = {'xc5200': {k: db[k] for k in ('tiles', 'links', 'regions', 'url', 'sha256')},
                      'xc2000': db['xc2000'], **{k: db[k] for k in SOURCES}}
            models = {p.split('-')[0]: info['family'] for p, info in db['parts'].items()}
            gz.write(b'{\n')
            gz.write(b'"models":'+json.dumps(models, separators=(',', ':')).encode())
            for family, group in groups.items():
                # Encode each tile as a patch against a compatible earlier
                # tile in this family. Only reuse byte-for-byte equal fields.
                compact = {}
                for kind, tile in group['tiles'].items():
                    peers = [k for k in compact if k.split('_')[0] == kind.split('_')[0]]
                    if peers:
                        base = group['tiles'][peers[0]]
                        compact[kind] = [peers[0], {k: v for k, v in tile.items() if v != base[k]}]
                    else:
                        compact[kind] = tile
                group['tiles'] = compact
                group['parts'] = {}
                # The pin lists are ordered around the die. Successive pad
                # numbers have small deltas even on the largest BGA parts.
                for part, info in db['parts'].items():
                    if info['family'] != family:
                        continue
                    offsets = []
                    previous = 0
                    for site in info['pins'].values():
                        index, slot = map(int, site[5:].split('_'))
                        assert index < 128 and slot < 4
                        value = ('WENS'.index(site[4])*128+index)*4+slot
                        offsets.append(value-previous)
                        previous = value
                    group['parts'][part] = dict(info, pins=[list(info['pins']), offsets])
                gz.write(b',\n"'+family.encode()+b'":'+json.dumps(group, separators=(',', ':')).encode())
            gz.write(b'\n}\n')


if __name__ == '__main__':
    main()
