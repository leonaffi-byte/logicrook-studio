# SPDX-License-Identifier: MPL-2.0
"""Check the published XC2064L-PC68 XACT 5.1.0 test vector, without redistributing it."""
from hashlib import sha256
from pathlib import Path
import sys
from open_xc4k_2000 import Classic, parse_serial
from open_xc4k_decode import check, read
from open_xc4k_fabric import database

SOURCE = ('https://raw.githubusercontent.com/shirriff/xc2064/'
          '4d35c218f50c1e340158c19d877eaa078751f888/obsolete/test/TEST1.RBT')
DIGEST = '2dcfe07eebb2bd8c82ba5b68a811045b6f495e10990336f8699ef6daa8a8d250'


def reference(raw):
    check(sha256(raw).hexdigest() == DIGEST, 'expected '+SOURCE)
    lines = raw.decode('ascii').splitlines()
    check('2064LPC68' in lines[0] and 'XACT version 5.1.0' in lines[6], 'reference metadata')
    bits = ''.join(lines[7:])
    f = Classic(database(), 'XC2064L-PC68')
    frames = parse_serial(f, int(bits, 2).to_bytes(len(bits)//8, 'big'))
    words = {}
    for key, (_, tile) in f.tiles.items():
        x, y = f.origin[key]
        h = tile['h']
        words[key] = sum(((frames[x+i] >> y) & ((1 << h)-1)) << (i*h)
                         for i in range(tile['w']))
    f.gather(words)
    # The accompanying TEST1.LCA defines every 3-input minterm in order
    # from CA through CH (F) and DA through DH (G).
    for y, attr in [(5, 'F'), (4, 'G')]:
        for x in range(8):
            tile = f.tiles[x, y][1]
            check(read(words[x, y], tile['fields']['CLB.'+attr][0]) == (1 << x),
                  'XACT minterm mismatch')
    for pin, mode, t in [('P6', 'PAD', 'LONG_IO_N'), ('P7', 'PAD', 'TIE_0'),
                          ('P8', 'Q', 'TIE_1'), ('P9', 'PAD', 'TIE_1')]:
        key, bel = f.pad(pin)
        tile = f.tiles[key][1]
        for field, value in [(tile['fields'][bel+'.MUX_I'], mode),
                             (tile['mux'][tile['pins'][bel+'.T']], t)]:
            check(read(words[key], field[0]) == field[1][value], 'XACT pad mismatch')
    print('XC2064L-PC68 XACT 5.1.0: 160 frames, 16 minterms, 4 pads checked')


if __name__ == '__main__':
    reference(Path(sys.argv[1]).read_bytes())
