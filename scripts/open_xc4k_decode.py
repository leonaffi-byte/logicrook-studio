# SPDX-License-Identifier: MPL-2.0
"""Decode classic Xilinx serial bytes and check active routing and logic against Yosys."""
from collections import defaultdict


def check(ok, message):
    if not ok:
        raise ValueError('readback: '+message)


def unframe(fabric, data):
    if fabric.series4:
        from open_xc4k_4000 import parse4
        return parse4(fabric, data)
    if fabric.classic:
        from open_xc4k_2000 import parse_serial
        return parse_serial(fabric, data)
    width = (fabric.height+7)//8
    check(len(data) == 38 + (width+5)*fabric.frames, 'wrong byte count')
    check(data[:2] == b'\xff\xf2' and data[5] == 255 and
          int.from_bytes(data[2:5], 'big') == 8*len(data)-7, 'bad header')
    check(data[-32:] == b'\xfe'+b'\xff'*31, 'bad postamble')
    crc = 0
    frames = []
    for i in range(fabric.frames):
        start = 6 + i*(width+5)
        packet = data[start:start+width+5]
        check(packet[0] == 254 and packet[-4] & 15 == 15 and packet[-3:] == b'\xff'*3,
              'bad frame markers')
        # Serial polynomial division, including the complemented check field.
        for j, byte in enumerate(packet):
            if j == width+1:
                check(byte >> 4 == 15-(crc >> 12), f'CRC at frame {i}')
            for shift in range(7, -1, -1):
                feedback = ((crc >> 15) ^ (byte >> shift) ^ 1) & 1
                crc = ((crc*2) & 65535) ^ (feedback*32773)
        bits = ''.join(f'{b:08b}' for b in packet[1:-4])
        if i == fabric.frames-1:
            check('1' not in bits[fabric.height-12:-12], 'bad terminal padding')
            bits = bits[:fabric.height-12]+'1'*12
        else:
            check('1' not in bits[fabric.height:], 'bad padding')
        frames.append(int(bits[:fabric.height][::-1], 2))
    check(not crc and frames[0] & 1, 'terminal CRC')
    return frames


def extract(fabric, frames):
    remaining = frames.copy()
    words = {}
    for key, (_, tile) in fabric.tiles.items():
        col, row = fabric.origin[key]
        mask = (1 << tile['h'])-1
        word = 0
        for n in reversed(range(tile['w'])):
            word = (word << tile['h']) | ((frames[col+n] >> row) & mask)
            remaining[col+n] |= mask << row
        words[key] = word
    if fabric.series3:
        for frame, bit in fabric.split_zero:
            remaining[frame] ^= 1 << bit
    check(all(v == (1 << fabric.height)-1 for v in remaining), 'unexpected splitter bit')
    return fabric.gather(words) if fabric.classic else words


def read(word, positions):
    value = 0
    for p in positions:
        value = 2*value + (((word >> (abs(p)-1)) & 1) ^ (p < 0))
    return value


def decode(fabric, image, pins, module, cells):
    from open_xc4k import adders, memories, ports, unpack
    words = extract(fabric, unframe(fabric, image))
    # Only the placement labels are needed for the state correspondence.
    # Resolve bidirectional switches first, then trace buffered drivers.
    parent, edges, changed = {}, [], set()
    classic = fabric.classic
    active_fields = {}
    fixed_outputs = set()
    sources = {}
    luts, regs, tri = unpack(module)
    pad_info = {}
    boundary = {n for _, direction, n in ports(module) if direction != 'output'}
    for label, direction, net in ports(module):
        key, bel = fabric.pad(pins[label])
        pad_info[label] = key, bel
        if not classic or fabric.series4:
            active_fields[key, bel+'.PULL'] = 'NONE'
        if direction != 'output':
            sources[(*key, fabric.tiles[key][1]['pins'][bel+'.I'])] = net
        if bel.startswith('HIO') and (direction == 'input' or net not in tri):
            tile = fabric.tiles[key][1]
            selector = tile['mux'][tile['pins'][bel+'.T']]
            shared = f'IMUX_IO_T[{int(bel[4])//2}]'
            pos, codes = tile['mux'][shared]
            check(read(words[key], selector[0]) == selector[1][shared] and
                  read(words[key], pos) == codes['TIE_0'], 'unexpected shared pad enable')
        if fabric.series3 and net in tri and (direction == 'inout' or net not in boundary):
            active_fields[key, bel+'.T'] = 1
        if direction == 'output' and (net not in tri or net in boundary):
            if classic and not fabric.series4:
                tile = fabric.tiles[key][1]
                name = tile['pins'][bel+'.T']
                pos, codes = tile['mux'][name]
                check(read(words[key], pos) == codes['TIE_0'], 'wrong XC2000 output enable')
                fixed_outputs.add((key, name))
            else:
                active_fields[key, bel+'.T'] = 0
    ram = memories(module)
    logic = {k: v for k, v in cells.items() if k[1] not in ('RAM', 'CIN', 'COUT', 'H')}
    h_luts = {key: value for (key, bel), value in cells.items() if bel == 'H'}
    for key, out in h_luts.items():
        active_fields[key, 'CLB.H'] = None
        active_fields[key, 'CLB.MUX_X'] = 'H'
        sources[fabric.wire(key, 'OUT_CLB_X')] = out
    chains = adders(module)
    seeds = {}
    covered = set()
    stages = {}
    for (seed, slot), placement in cells.items():
        if slot != 'CIN':
            continue
        col, row = seed
        name, offset, count = placement
        bits = chains[name]
        check(0 <= offset < offset+count <= len(bits) and offset%2 == 0, 'invalid chain segment')
        carry_in = bits[offset-1][3] if offset else '0'
        seeds[seed] = carry_in
        active_fields[seed, 'CLB.CARRY_FGEN'] = 'F1'
        if offset+count < len(bits):
            tap = col, row+1+count//2
            carry = bits[offset+count-1][3]
            check(count%2 == 0 and cells.get((tap, 'COUT')) == carry, 'missing carry tap')
            active_fields[tap, 'CLB.F'] = 0xff00
            pos, codes = fabric.tiles[tap][1]['mux']['IMUX_CLB_F4']
            check(read(words[tap], pos) == codes['SPECIAL_CLB_CIN'], 'carry tap selection')
            fixed_outputs.add((tap, 'IMUX_CLB_F4'))
            sources[fabric.wire(tap, 'OUT_CLB_X')] = carry
        for i, (a, b, out, co) in enumerate(bits[offset:offset+count]):
            check((name, offset+i) not in covered, 'overlapping carry chain')
            covered.add((name, offset+i))
            key = col, row+1+i//2
            bel, bank = ('CLBG', 'G') if i%2 else ('CLB', 'F')
            check((key, bel) in logic and logic[key, bel][0] == out, 'broken carry column')
            stages[out] = a, b, carry_in, co
            carry_in = co
            active_fields[key, 'CLB.CARRY_FGEN'] = 'F1'
            active_fields[key, 'CLB.CARRY_OP2_ENABLE'] = 1
            active_fields[key, 'CLB.CARRY_'+bank+'PROP'] = 'XOR'
            mux, source = (('IMUX_CLB_G2', 'SPECIAL_CLB_COUT0') if i%2 else
                           ('IMUX_CLB_F4', 'SPECIAL_CLB_CIN'))
            switch = (col, key[1]-1) if i%2 else key
            pos, codes = fabric.tiles[switch][1]['mux'][mux]
            check(read(words[switch], pos) == codes[source], 'carry input selection')
            fixed_outputs.add((switch, mux))
    check(len(covered) == sum(map(len, chains.values())), 'incomplete carry chain')
    locations = {v: key for (key, bel), v in cells.items() if bel == 'RAM'}
    check(set(locations) == set(ram), 'missing RAM')
    for name, key in locations.items():
        signals, outputs, init, falling = ram[name]
        tile = fabric.tiles[key][1]
        for port, net in outputs.items():
            sources[fabric.wire(key, tile['pins']['CLB.'+port])] = net
        dual = 'Y' in outputs
        for bank in ('F', 'G') if dual else ('F',):
            active_fields[key, 'CLB.'+bank] = init
            active_fields[key, 'CLB.'+bank+'_RAM_ENABLE'] = 1
        active_fields[key, 'CLB.RAM_SYNC_ENABLE'] = 1
        active_fields[key, 'CLB.RAM_DP_ENABLE'] = dual
        active_fields[key, 'CLB.RAM_CLK_INV'] = falling
    for (key, bel), (x, q, *_) in logic.items():
        tile = fabric.tiles[key][1]
        if x is not None and not (key in h_luts and bel == 'CLB'):
            output = 'CLB.Y' if bel == 'CLBG' else bel+'.X'
            sources[fabric.wire(key, tile['pins'][output])] = x
        if q is not None:
            suffix = '.XQ' if fabric.series4 else '.Y' if classic else '.Q'
            output = 'CLB.YQ' if bel == 'CLBG' else bel+suffix
            sources[fabric.wire(key, tile['pins'][output])] = q
            edge, init = regs[q][4:]
            if fabric.series4:
                ff = 'CLB.FFY' if bel == 'CLBG' else 'CLB.FFX'
                if bel == 'CLBG':
                    active_fields[key, 'CLB.MUX_DY'] = 'G'
                active_fields[key, ff+'_SRVAL'] = init
                active_fields[key, ff+'_CLK_INV'] = edge
            else:
                check(not init, 'unsupported initial value')
                active_fields[key, 'CLB.K' if classic else bel+'.CK'] = edge
            if fabric.series4:
                active_fields[key, ff+'_EC_ENABLE'] = int(regs[q][2] is not None)
                active_fields[key, ff+'_SR_ENABLE'] = int(regs[q][3] is not None)
            elif fabric.series3:
                active_fields[key, 'CLB.EC_ENABLE'] = int(regs[q][2] is not None)
                active_fields[key, 'CLB.RD_ENABLE'] = int(regs[q][3] is not None)
            elif classic:
                active_fields[key, 'CLB.MUX_RES'] = 'D' if regs[q][3] is not None else 'TIE_0'
            else:
                active_fields[key, bel+'.CE_ENABLE'] = int(regs[q][2] is not None)
                active_fields[key, bel+'.CLR_ENABLE'] = int(regs[q][3] is not None)
        active_fields[key, ('CLB.G' if bel == 'CLBG' else bel+('.F' if classic else '.LUT'))] = None

    def root(node):
        while node in parent:
            node = parent[node]
        return node

    idle_edges = {}
    occupied = {key for key, _ in active_fields}
    for key, (kind, tile) in fabric.tiles.items():
        word = words[key]
        # A repeated idle tile has exactly the same enabled directed buffers.
        # Resolve their physical endpoints afresh. Never skip a changed word.
        cacheable = fabric.series4 and key not in occupied and word == fabric.base[key]
        if cacheable and kind in idle_edges:
            for src, dst, tag in idle_edges[kind]:
                edges.append((fabric.wire(key, src), fabric.wire(key, dst), (key, tag), False))
            continue
        local = []
        delta = word ^ fabric.base[key]
        # Retain fixed buffers and default muxes even for unchanged tiles.
        for src, dst, p, both in tile['switches']:
            if p and not ((word >> (abs(p)-1) & 1) ^ (p < 0)):
                continue
            a, b = fabric.wire(key, src), fabric.wire(key, dst)
            if p:
                delta &= ~(1 << (abs(p)-1))
                changed.add((key, p))
            if cacheable:
                check(not both and not p, 'unexpected default pass')
                local.append((src, dst, p))
            if both:
                check(root(a) != root(b), 'redundant pass loop')
                parent[root(a)] = root(b)
                edges.append((a, b, (key, p), True))
            else:
                edges.append((a, b, (key, p), False))
        for dst, (positions, values) in tile['mux'].items():
            code = read(word, positions)
            src = next((s for s, v in values.items() if v == code), None)
            check(src is not None and not src.startswith('~'), f'invalid mux {key} {dst}')
            if code != read(fabric.base[key], positions):
                changed.add((key, dst))
                for p in positions:
                    delta &= ~(1 << (abs(p)-1))
            if src != 'off':
                if cacheable:
                    local.append((src, dst, dst))
                edges.append((fabric.wire(key, src), fabric.wire(key, dst), (key, dst), False))
        for name, (pos, values) in tile['fields'].items():
            if (key, name) not in active_fields:
                continue
            expected = active_fields[key, name]
            if expected is not None:
                check(read(word, pos) == values.get(expected, expected), f'bad {name} at {key}')
            for p in pos:
                delta &= ~(1 << (abs(p)-1))
        if cacheable:
            idle_edges[kind] = local
        check(not delta, f'unexplained bit at {key} offset {delta.bit_length()-1}')

    drivers, switches = defaultdict(list), defaultdict(list)
    for a, b, tag, both in edges:
        if both:
            switches[a].append((b, tag))
            switches[b].append((a, tag))
        else:
            drivers[root(b)].append((b, a, tag))
    for node in sources:
        drivers[root(node)].append((node, None, None))
    check(all(len(d) == 1 for d in drivers.values()), 'multiply driven wire')
    visited = fixed_outputs

    def trace(node, clock=False):
        seen = set()
        global_buffer = False
        while True:
            component = root(node)
            check(component not in seen, 'routing cycle')
            seen.add(component)
            check(component in drivers, f'undriven {node}')
            dest, src, tag = drivers[component][0]
            if dest != node:
                todo = [(node, None, [])]
                while todo:
                    here, prev, path = todo.pop()
                    if here == dest:
                        visited.update(path)
                        break
                    for other, switch in switches[here]:
                        if other != prev:
                            todo.append((other, here, path+[switch]))
                else:
                    raise ValueError('broken pass tree')
            if src is None:
                check(not clock or global_buffer, 'missing global clock')
                return sources[dest]
            global_buffer |= str(tag[1]).startswith('IMUX_BUFG')
            visited.add(tag)
            node = src

    observed = {}
    recovered = {}
    for key, out in h_luts.items():
        tile = fabric.tiles[key][1]
        table = read(words[key], tile['fields']['CLB.H'][0])
        g, f = (logic[key, bel][0] for bel in ('CLBG', 'CLB'))
        args, truth = luts[out]
        external = trace(fabric.wire(key, tile['pins']['CLB.C1'])) if len(args) == 3 else '0'
        check(set(args) == ({g, f, external} if len(args) == 3 else {g, f}), 'wrong H inputs')
        for address in range(8):
            values = {g: address & 1, f: address >> 2, external: (address >> 1) & 1}
            index = sum(values[n] << i for i, n in enumerate(args))
            check((truth >> index) & 1 == (table >> address) & 1, 'H LUT truth table')
        recovered[out] = [g, external, f], table
    for key, incoming in seeds.items():
        check(trace(fabric.wire(key, 'IMUX_CLB_F1')) == incoming, 'incorrect carry seed')
    for name, key in locations.items():
        tile = fabric.tiles[key][1]
        for port, net in ram[name][0].items():
            signal = trace(fabric.wire(key, tile['pins']['CLB.'+port]), clock=port == 'K')
            check(signal == net, 'incorrect RAM '+port)
            observed[name, port] = signal
    for (key, bel), (x, q, *_) in logic.items():
        tile = fabric.tiles[key][1]
        table = read(words[key], tile['fields'][('CLB.G' if bel == 'CLBG' else bel+('.F' if classic else '.LUT'))][0])
        if x in stages:
            a, b, ci, co = stages[x]
            expected_inputs, gold = [a, b], None
        elif isinstance(x, int) and x < 0:
            expected_inputs, gold = [-x], 1
        elif x in luts:
            expected_inputs, gold = luts[x]
        elif q is not None:
            expected_inputs, gold = [regs[q][0]], 2
        else:
            expected_inputs, gold = [], int(x)
        arguments = ['CLB.A', 'CLB.B', 'CLB.C', 'CLB.D'] if classic and not fabric.series4 else [f'{bel}.F{i+1}' for i in range(4)]
        if fabric.series3 and x is None and table == 0xff00:
            arguments, gold = ['CLB.D'], 2
        if bel == 'CLBG':
            arguments = ['CLB.G1', 'CLB.G4'] if x in stages else [f'CLB.G{i+1}' for i in range(4)]
        inputs = [trace(fabric.wire(key, tile['pins'][arg])) for arg in arguments[:len(expected_inputs)]]
        check(inputs == expected_inputs, f'wrong LUT inputs at {key} {bel}')
        if x in stages:
            for address in range(16):
                check((table >> address) & 1 == (address & 11).bit_count() % 2, 'carry sum LUT')
            # Figure 14. Propagate the previous carry on XOR, otherwise
            # generate from F1 (or G4). The second LUT input is local COUT0.
            recovered[co] = [*inputs, ci], 0xe8
            recovered[x] = [*inputs, ci], 0x96
        else:
            depth = 8 if classic and not (fabric.series3 or fabric.series4) else 16
            for address in range(depth):
                index = address >> 3 if arguments == ['CLB.D'] else address % (1 << len(inputs))
                check((table >> address) & 1 == (gold >> index) & 1,
                      f'LUT truth table mismatch at {key} {bel}')
            if x is not None:
                recovered[x] = inputs, table
        if q is not None:
            observed[q, 'D'] = x if x is not None else inputs[0]
            for port, n in zip(('CK', 'CE', 'CLR'), regs[q][1:]):
                if n is not None:
                    name = {'CK':'K', 'CE':'EC', 'CLR':'RD' if fabric.series3 else 'D'}[port] if classic else port
                    if fabric.series4:
                        name = {'CK':'K', 'CE':'C4', 'CLR':'C3'}[port]
                    block = 'CLB' if fabric.series4 else bel
                    wire = fabric.wire(key, tile['pins'][block+'.'+name])
                    observed[q, port] = trace(wire, clock=(port == 'CK'))
    for label, direction, net in ports(module):
        key, bel = pad_info[label]
        if direction != 'input':
            tile = fabric.tiles[key][1]
            observed[label, 'O'] = trace((*key, tile['pins'][bel+'.O']))
            if net in tri and (direction == 'inout' or net not in boundary):
                observed[label, 'T'] = trace((*key, tile['pins'][bel+'.T']))
    check(changed <= visited, f'unexplained enabled switches {list(changed-visited)[:3]}')
    return recovered, observed


def verify(fabric, image, module, pins, cells, yosys, directory):
    """Prove combinational equivalence with Q cutpoints and D/control observations."""
    from open_xc4k import adders, memories, ports, run_yosys, unpack
    recovered, actual = decode(fabric, image, pins, module, cells)
    original, regs, tri = unpack(module)
    inputs = {n for _, direction, n in ports(module) if direction != 'output'}
    expected = {}
    ram = memories(module)
    for name, (signals, _, _, _) in ram.items():
        for port, net in signals.items():
            expected[name, port] = net
    for q, signals in regs.items():
        for p, n in zip(('D', 'CK', 'CE', 'CLR'), signals):
            if n is not None:
                expected[q, p] = n
    for name, direction, n in ports(module):
        if direction == 'input':
            continue
        if n in tri and (direction == 'inout' or n not in inputs):
            expected[name, 'O'], expected[name, 'T'] = tri[n]
        else:
            expected[name, 'O'] = n
    inverted = {key for key in expected if key[1] == 'T' and fabric.info['family'] == 'xc2000'}
    check(actual == {k: -n if k in inverted else n for k, n in expected.items()},
          'wrong pin, register input or control')
    cut = sorted(inputs | regs.keys())

    def model(name, logic, outputs):
        def wire(n):
            if isinstance(n, str):
                return f"1'b{n}"
            return f'n{n}' if n >= 0 else f'inverted{-n}'
        state_bits = 16*len(ram)
        lines = [f'module {name}(input [{max(1,len(cut)+state_bits)-1}:0] a, '
                 f'output [{len(outputs)+state_bits-1}:0] y);']
        for i, net in enumerate(cut):
            lines.append(f'wire {wire(net)} = a[{i}];')
        for n in logic:
            if isinstance(n, int):
                lines.append(f'wire {wire(n)};')
        # Compare the raw Yosys read/write ports with the decoded F/G
        # addresses and C controls for every possible 16-bit memory state.

        def address(bits):
            return '{'+','.join(map(wire, reversed(bits)))+'}'

        for index, (block, (_, ports_out, _, _)) in enumerate(ram.items()):
            state = f'mem{index}'
            lines.append(f'wire [15:0] {state} = a[{len(cut)+16*index} +: 16];')
            if name == 'gold':
                c = module['cells'][block]['connections']
                reads = [(net, c['RD_ADDR'][4*i:4*i+4]) for i, net in enumerate(c['RD_DATA'])]
                wa, we, data = c['WR_ADDR'], c['WR_EN'][0], c['WR_DATA'][0]
            else:
                wa = [outputs[block, f'F{i}'] for i in range(1,5)]
                we, data = outputs[block, 'C3'], outputs[block, 'C2']
                reads = [(net, wa if port == 'X' else [outputs[block, f'G{i}'] for i in range(1,5)])
                         for port, net in ports_out.items()]
            for net, bits in reads:
                lines.append(f'wire {wire(net)} = {state}[{address(bits)}];')
            for bit in range(16):
                result = len(outputs)+index*16+bit
                lines.append(f"assign y[{result}] = ({wire(we)} && {address(wa)} == 4'd{bit}) "
                             f'? {wire(data)} : {state}[{bit}];')
        for n, (args, table) in logic.items():
            if isinstance(n, int):
                lines.append(f"assign {wire(n)} = 16'h{table:04x} >> {address(args)};")
        if name == 'gold':
            for bits in adders(module).values():
                def vector(index):
                    return '{'+','.join(wire(bit[index]) for bit in reversed(bits))+'}'
                for _, _, result, _ in bits:
                    lines.append(f'wire {wire(result)};')
                lines.append(f'assign {vector(2)} = {vector(0)} + {vector(1)};')
        for i, k in enumerate(expected):
            inv = '~' if name == 'gate' and k in inverted else ''
            lines.append(f'assign y[{i}] = {inv}{wire(outputs[k])};')
        return '\n'.join(lines+['endmodule', ''])

    check(bool(expected), 'no observable output')
    (directory/'proof.v').write_text(model('gold', original, expected)+model('gate', recovered, actual),
                                     encoding='ascii')
    run_yosys(yosys, directory, """read_verilog proof.v
miter -equiv -flatten gold gate proof
prep -top proof
sat -verify -prove trigger 0 proof
""")


def main():
    import json
    from pathlib import Path
    import subprocess
    import sys
    import tempfile
    from open_xc4k import Mapping, arguments, synthesize, target

    args = arguments(__doc__, readback=True)
    try:
        part, pins, fabric = target(args)
        image = args.image.read_bytes()
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            module = synthesize(args, directory)
            # Recreate only the deterministic cell labels. No routes or
            # settings from the encoder enter the readback comparison.
            cells = Mapping(fabric, module, pins).cells
            verify(fabric, image, module, pins, cells, args.yosys, directory)
        print(json.dumps(dict(part=args.device.upper(), device_package=part, bytes=len(image), verified=True)))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f'open_xc4k_decode: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
