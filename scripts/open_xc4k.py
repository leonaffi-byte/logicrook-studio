# SPDX-License-Identifier: MPL-2.0
"""Experimental vendor-free XC2000, XC3000, XC4000, Spartan and XC5200 RTL to serial configuration."""
import argparse
from collections import Counter, defaultdict
import hashlib
from heapq import heappop, heappush
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from time import perf_counter

import open_tristate
from open_xc4k_fabric import Fabric, database, frame_image, set_field


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run_yosys(exe, directory, script):
    (directory/'run.ys').write_text(script, encoding='utf-8')
    result = subprocess.run([exe, '-q', '-s', 'run.ys'], cwd=directory, capture_output=True,
                            text=True, errors='replace', timeout=90,
                            env=dict(os.environ, TEMP=str(directory), TMP=str(directory)))
    require(not result.returncode, 'Yosys failed ' + result.stderr[-1400:])


def synthesize(args, directory):
    require(re.fullmatch(r'[a-zA-Z_]\w*', args.top), 'invalid top module name')
    paths = []
    for source in args.source:
        path = source.resolve(strict=True).as_posix()
        require(not any(c in path for c in '"\r\n'), 'invalid source path')
        paths.append(f'read_verilog -sv "{path}"')
    lines = '\n'.join(open_tristate.resolve(args.yosys, directory, paths, args.top))
    classic = args.device.upper().startswith('XC20')
    remap = 'dffunmap -ce-only\ntechmap\nabc -lut 3\nclean' if classic else ''
    advanced = args.device.upper().startswith(('XC4', 'XCS'))
    snapshot = 'design -save logical' if advanced else ''
    export = 'design -load logical\nwrite_json logical.json' if advanced else ''
    run_yosys(args.yosys, directory, f"""{lines}
hierarchy -check -top {args.top}
proc
flatten
tribuf
opt
check -assert
{snapshot}
synth -top {args.top} -lut {3 if classic else 4}
{remap}
check -assert
write_json mapped.json
{export}
""")
    module = json.loads((directory/'mapped.json').read_bytes())['modules'][args.top]
    if advanced:
        logical = json.loads((directory/'logical.json').read_bytes())['modules'][args.top]
        if any(c['type'] in ('$memwr_v2', '$add') for c in logical['cells'].values()):
            # Preserve synchronous memories and adders before generic LUT
            # mapping. Keep the ordinary synthesis result for other shapes.
            run_yosys(args.yosys, directory, f"""read_json logical.json
synth -top {args.top} -lut 4 -run :fine
opt -full
techmap t:$alu %n
opt
abc -lut 4
clean
check -assert
write_json blocks.json
""")
            candidate = open_tristate.clean(json.loads((directory/'blocks.json').read_bytes())['modules'][args.top])
            if eligible(candidate, args.device.upper()):
                module = candidate
    if any(cell['type'].startswith('$_SDFF') or cell['type'] == '$_DFFE_PN_'
           for cell in module['cells'].values()):
        # Lower synchronous controls to the D cone. Keep asynchronous reset
        # on the storage element, so clock-independent behavior is preserved.
        run_yosys(args.yosys, directory, f"""read_json mapped.json
hierarchy -top {args.top}
dffunmap
techmap
abc -lut {3 if classic else 4}
clean
check -assert
write_json remapped.json
""")
        module = json.loads((directory/'remapped.json').read_bytes())['modules'][args.top]
    return open_tristate.clean(module)


def memories(module):
    """Normalize 16x1 memories to write-address readback and optional DP read."""
    blocks = {}
    for name, cell in module['cells'].items():
        if cell['type'] != '$mem_v2':
            continue
        c, p = cell['connections'], cell['parameters']
        for field, value in dict(ABITS=4, OFFSET=0, SIZE=16, WIDTH=1, WR_PORTS=1,
                                 WR_CLK_ENABLE=1, RD_CLK_ENABLE=0).items():
            require(int(p[field], 2) == value, 'unsupported RAM '+field)
        count = int(p['RD_PORTS'], 2)
        require(count in (1, 2) and c['RD_EN'] == ['1']*count and
                c['RD_SRST'] == c['RD_ARST'] == ['0']*count, 'unsupported RAM read ports')
        address = c['WR_ADDR']
        reads = [(c['RD_ADDR'][i*4:i*4+4], n) for i, n in enumerate(c['RD_DATA'])]
        primary = next((r for r in reads if r[0] == address), None)
        if primary:
            reads.remove(primary)
        require(len(reads) <= 1, 'too many independent RAM addresses')
        inputs = dict(zip(('F1', 'F2', 'F3', 'F4'), address))
        inputs.update(C2=c['WR_DATA'][0], C3=c['WR_EN'][0], K=c['WR_CLK'][0])
        outputs = {'X': primary[1]} if primary else {}
        if reads:
            inputs.update(zip(('G1', 'G2', 'G3', 'G4'), reads[0][0]))
            outputs['Y'] = reads[0][1]
        init = int(p['INIT'].replace('x', '0'), 2)
        blocks[name] = inputs, outputs, init, p['WR_CLK_POLARITY'] == '0'
    return blocks


def adders(module):
    result = {}
    for name, cell in module['cells'].items():
        if cell['type'] != '$alu':
            continue
        c = cell['connections']
        width = len(c['Y'])
        a, b = (c[p]+['0']*width for p in ('A', 'B'))
        result[name] = list(zip(a, b, c['Y'], c['CO']))
    return result


def eligible(module, device):
    try:
        ram = memories(module)
    except ValueError:
        return False
    if ram and not (device.startswith('XCS') or device.split('-')[0].endswith(('E', 'EX', 'XL', 'XLA', 'XV'))):
        return False
    add = adders(module)
    if add:
        for c in module['cells'].values():
            if c['type'] == '$alu' and (c['connections']['BI'] != ['0'] or
                    c['connections']['CI'] != ['0'] or any(int(c['parameters'][k], 2)
                    for k in ('A_SIGNED', 'B_SIGNED'))):
                return False
    return bool(ram or add) and all(c['type'] in ('$alu', '$mem_v2', '$lut', '$_TBUF_') or
                             c['type'].startswith('$_DFF') for c in module['cells'].values())


def constraints(text, info):
    pins = {}
    for line in text.splitlines():
        words = line.partition('#')[0].split()
        if not words:
            continue
        require(len(words) == 3 and words[0] == 'set_io', f'invalid PCF line {line}')
        name, pin = words[1], words[2].upper()
        require(pin in info['pins'], f'unknown or unavailable package pin {pin}')
        require(pin not in pins.values() and name not in pins, f'duplicate constraint {line}')
        pins[name] = pin
    return pins


def ports(module):
    for name, port in module['ports'].items():
        bits = port['bits']
        for i, net in enumerate(bits):
            index = (len(bits)-i-1 if port.get('upto') else i) + port.get('offset', 0)
            label = f'{name}[{index}]' if len(bits) > 1 or 'offset' in port else name
            yield label, port['direction'], net


def unpack(module):
    luts, regs, tri = {}, {}, {}
    initial = {}
    for net in module['netnames'].values():
        init = net.get('attributes', {}).get('init', '')
        for bit, value in zip(net['bits'], reversed(init)):
            if value == 'x':
                continue
            require(value in '01' and initial.get(bit, value) == value, 'invalid power-up state')
            initial[bit] = value
    for cell in module['cells'].values():
        typ, c = cell['type'], cell['connections']
        if typ == '$lut':
            luts[c['Y'][0]] = (c['A'], int(cell['parameters']['LUT'], 2))
        elif re.fullmatch(r'\$_DFF(?:_[PN](?:P[01])?|E_[PN](?:P[01])?P)_', typ):
            q = c['Q'][0]
            mode = typ.split('_')[2]
            value = mode[2] if 'R' in c else initial.get(q, '0')
            require(initial.get(q, value) == value, 'power-up conflicts with asynchronous set/reset')
            regs[q] = tuple(c.get(p, [None])[0] for p in 'DCER') + (mode[0] == 'N', int(value))
        elif typ in ('$mem_v2', '$alu'):
            continue
        elif typ == '$_TBUF_':
            require(c['Y'][0] not in tri, 'multiple tri-state drivers')
            tri[c['Y'][0]] = c['A'][0], c['E'][0]
        else:
            raise ValueError(f'unsupported mapped primitive {typ}')
    require(all(bit in regs or state == '0' for bit, state in initial.items()), 'unmapped initialization')
    return luts, regs, tri


class Mapping:
    def __init__(self, fabric, module, pins):
        self.fabric, self.pins = fabric, pins
        self.words = fabric.base.copy()
        self.sources, self.sinks, self.cells = {}, defaultdict(list), {}
        luts, regs, tri = unpack(module)
        classic = fabric.classic
        hio = fabric.info['family'] == 'xc4000h'
        shared = defaultdict(list)
        if hio:
            for name, direction, net in ports(module):
                if direction != 'input' and net in tri:
                    key, bel = fabric.pad(pins[name])
                    shared[key, int(bel[4])//2].append(tri[net][1])
        self.registers, self.tristates = len(regs), len(tri)
        ram = memories(module)
        self.clocks = {r[1] for r in regs.values()} | {signals['K'] for signals, *_ in ram.values()}
        require(len(self.clocks) <= 1 or fabric.series4 or not classic,
                'only one supported global clock on XC2000/3000')
        require(set(pins) == {name for name, _, _ in ports(module)}, 'PCF must bind every port exactly once')
        pad_nets = {}
        inputs = {n for _, d, n in ports(module) if d != "output"}
        for name, direction, net in ports(module):
            key, bel = fabric.pad(pins[name])
            pad_nets[net] = key
            if not classic or fabric.series4:
                self.field(key, bel+'.PULL', 'NONE')
            if direction != 'output':
                self.drive(net, self.pin(key, bel, 'I'))
            if direction != 'input':
                if net in tri and (direction == 'inout' or net not in inputs):
                    data, enable = tri.pop(net)
                    if fabric.series3:
                        self.field(key, bel+'.T', 1)
                    elif fabric.info['family'] == 'xc2000':
                        # T is active high for high-Z. No pad inverter on XC2000.
                        require(isinstance(enable, int), 'constant XC2000 tri-state enable')
                        luts[-enable] = ([enable], 1)
                        enable = -enable
                    if hio:
                        # Never let the enable of a lone pad drive its idle sibling.
                        pair = int(bel[4])//2
                        enables = shared[key, pair]
                        tile = fabric.tiles[key][1]
                        mux = tile['mux'][tile['pins'][bel+'.T']]
                        if len(enables) == 2 and enables[0] == enables[1]:
                            control = f'IMUX_IO_T[{pair}]'
                        else:
                            control = next(k for k in mux[1] if not k.startswith('IMUX_IO_T'))
                        self.words[key] = set_field(self.words[key], mux, control)
                        self.sinks[enable].append(fabric.wire(key, control))
                    else:
                        self.sinks[enable].append(self.pin(key, bel, 'T'))
                else:
                    require(direction == 'output', 'inout requires a single tri-state driver')
                    if classic and not fabric.series4:
                        tile = fabric.tiles[key][1]
                        self.words[key] = set_field(self.words[key], tile['mux'][tile['pins'][bel+'.T']], 'TIE_0')
                    else:
                        self.field(key, bel+'.T', 0)
                    data = net
                self.sinks[data].append(self.pin(key, bel, 'O'))
        require(not tri, 'internal tri-state driver')
        require(self.clocks <= self.sources.keys(), 'clock must be a primary input')
        sites = [k for k, (kind, _) in fabric.tiles.items() if kind.startswith('CLB')]
        self.rams = len(ram)
        for name, (signals, outputs, init, falling) in ram.items():
            require(sites and fabric.series4, 'no CLB available for LUT RAM')
            key = min(sites, key=lambda k: abs(k[0]-fabric.w//2)+abs(k[1]-fabric.h//2))
            sites.remove(key)
            self.cells[key, 'RAM'] = name
            dual = 'Y' in outputs
            for attr, value in dict(F=init, F_RAM_ENABLE=1, RAM_SYNC_ENABLE=1,
                                    RAM_DP_ENABLE=dual, RAM_CLK_INV=falling).items():
                self.field(key, 'CLB.'+attr, value)
            if dual:
                self.field(key, 'CLB.G', init)
                self.field(key, 'CLB.G_RAM_ENABLE', 1)
            for port, net in signals.items():
                self.sinks[net].append(self.pin(key, 'CLB', port))
            for port, net in outputs.items():
                self.drive(net, self.pin(key, 'CLB', port))
        self.h_luts = 0
        if fabric.series4:
            self.pack_h(luts, regs, sites, module)
        # An upward chain starts with an explicit zero on F1 of a seed
        # CLB. Its F stage generates F1 and its G stage propagates it.
        forced = {}
        self.carry_bits = 0
        for name, bits in adders(module).items():
            # Export the last carry through the next F4 when changing
            # columns. Re-enter the next seed via ordinary routing on F1.
            offset = 0
            while offset < len(bits):
                remaining = len(bits)-offset
                bridge = remaining > 2*(fabric.h-3)
                count = 2*(fabric.h-4) if bridge else remaining
                height = 1+(count+1)//2+int(bridge)
                free = set(sites)
                runs = [(x, y) for x, y in sites if y+height < fabric.h and
                        all((x, y+i) in free for i in range(height))]
                require(runs, 'no contiguous column for carry chain')
                col, row = min(runs, key=lambda k: abs(k[0]-fabric.w//2)+abs(k[1]+height//2-fabric.h//2))
                for i in range(height):
                    sites.remove((col, row+i))
                seed = col, row
                self.cells[seed, 'CIN'] = name, offset, count
                self.field(seed, 'CLB.CARRY_FGEN', 'F1')
                incoming = bits[offset-1][3] if offset else '0'
                self.sinks[incoming].append(self.pin(seed, 'CLB', 'F1'))
                if bridge:
                    tap = col, row+height-1
                    carry_out = bits[offset+count-1][3]
                    self.cells[tap, 'COUT'] = carry_out
                    self.field(tap, 'CLB.F', 0xff00)
                    field = fabric.tiles[tap][1]['mux']['IMUX_CLB_F4']
                    self.words[tap] = set_field(self.words[tap], field, 'SPECIAL_CLB_CIN')
                    self.drive(carry_out, self.pin(tap, 'CLB', 'X'))
                for i, (a, b, out, carry) in enumerate(bits[offset:offset+count]):
                    key = col, row+1+i//2
                    bank = 'G' if i%2 else 'F'
                    forced[out] = key, bank
                    luts[out] = [a, b], 0x9966
                    self.field(key, 'CLB.CARRY_OP2_ENABLE', 1)
                    self.field(key, 'CLB.CARRY_FGEN', 'F1')
                    self.field(key, 'CLB.CARRY_'+bank+'PROP', 'XOR')
                    source = 'SPECIAL_CLB_CIN' if bank == 'F' else 'SPECIAL_CLB_COUT0'
                    # G2_N terminates at the switchbox one row south.
                    mx, my, mux = self.pin(key, 'CLB', 'F4' if bank == 'F' else 'G2')
                    switch = mx, my
                    field = fabric.tiles[switch][1]['mux'][mux]
                    self.words[switch] = set_field(self.words[switch], field, source)
                    self.carry_bits += 1
                offset += count
        # Pack LUTs into the D input of their consuming register where possible.
        groups = []
        packed_controls = {}
        for q, (d, clk, ce, rst, edge, init) in regs.items():
            if d in forced and packed_controls.setdefault(forced[d][0], (clk, ce, rst)) != (clk, ce, rst):
                groups.append((None, q, [d], 2, clk, ce, rst))
            elif d in luts:
                a, lut = luts.pop(d)
                groups.append((d, q, a, lut, clk, ce, rst))
            else:
                groups.append((None, q, [d], 2, clk, ce, rst))
        groups.extend((x, None, a, lut, None, None, None) for x, (a, lut) in luts.items())
        for val in ('0', '1'):
            if val in self.sinks or any(val in g[2] or val in g[4:] for g in groups):
                groups.append((val, None, [], int(val), None, None, None))
        # Walk simple register chains in net order, keeping adjacent stages
        # in the same CLB or in the next row of a serpentine column.
        shift = {}
        capacity = 2 if fabric.series4 else 1 if classic else 4
        if len(groups) > 1 and all(x is None and q is not None for x, q, *_ in groups):
            stages = {reg[0]: q for q, reg in regs.items()}
            heads = set(stages)-set(regs)
            if len(heads) == 1 and len(stages) == len(regs) and len({r[1:4] for r in regs.values()}) == 1:
                chain = []
                net = heads.pop()
                while net in stages:
                    net = stages.pop(net)
                    chain.append(net)
                if not stages:
                    order = sorted(sites, key=lambda k: (k[0], k[1] if k[0]%2 else -k[1]))
                    shift = dict(zip(chain, (k for k in order for _ in range(capacity))))
                    require(len(shift) == len(chain), 'no compatible logic cell available')
                    sequence = {n: i for i, n in enumerate(chain)}
                    groups.sort(key=lambda g: sequence[g[1]])
        occupancy = Counter()
        placed = {}
        # Group cones near their consumers. Fixed IO remains authoritative.
        neighbours = defaultdict(list)
        # Dense registered feedback on XC5200 congests the shared CLB
        # switchboxes if every consumer is pulled toward its predecessors.
        self.spread_feedback = (not classic and len(groups)*3 > len(sites) and
                                all(x is not None and q is not None for x, q, *_ in groups))
        if len(groups) > 16 and not self.spread_feedback:
            for out, reg, args, *_ in groups:
                for net in args:
                    for result in (out, reg):
                        if result is not None and isinstance(net, int):
                            neighbours[net].append(result)
                            neighbours[result].append(net)
        controls = {}
        for x, q, inputs, lut, clk, ce, rst in groups:
            anchors = [pad_nets[n] for n in [x, q, *inputs, ce, rst] if n in pad_nets]
            if not anchors:
                anchors = [placed[n] for result in (x, q) for n in neighbours[result] if n in placed]
            if not anchors:
                anchors = [(fabric.w//2, fabric.h//2)]

            def score(k):
                return (sum(abs(k[0]-a)+abs(k[1]-b) for a, b in anchors) + 4*occupancy[k],
                        abs(k[0]-fabric.w//2)+abs(k[1]-fabric.h//2), k)

            bank = 'F'
            if x in forced:
                key, bank = forced[x]
            elif q in shift:
                key = shift[q]
                if fabric.series4 and occupancy[key]:
                    bank = 'G'
            else:
                allowed = [k for k in sites if occupancy[k] < capacity and
                           (q is None or controls.get(k, (clk, ce, rst)) == (clk, ce, rst))]
                require(allowed, 'no compatible logic cell available')
                key = min(allowed, key=score)
                if fabric.series4 and occupancy[key]:
                    bank = 'G'
            bel = ('CLBG' if bank == 'G' else 'CLB') if classic else f'LC[{occupancy[key]}]'
            occupancy[key] += 1
            for net in (x, q):
                if net is not None:
                    placed[net] = key
            self.cells[key, bel] = x, q, inputs, lut, clk, ce, rst
            table = lut if x in forced else sum(((lut >> (i % (1 << len(inputs)))) & 1) << i
                     for i in range(8 if classic and not (fabric.series3 or fabric.series4) else 16))
            direct_d = (fabric.series3 and q in shift and inputs[0] in shift and
                        shift[inputs[0]] == (key[0], key[1]-1))
            if direct_d:
                table = 0xff00
            self.field(key, 'CLB.'+bank if classic else bel+'.LUT', table)
            if x is not None:
                self.drive(x, self.pin(key, bel, 'X'))
            if q is not None:
                self.drive(q, self.pin(key, bel, 'Q'))
                controls[key] = clk, ce, rst
                edge, init = regs[q][4:]
                require(not init or fabric.series4, 'set or nonzero power-up requires XC4000/Spartan')
                if fabric.series4:
                    ff = 'CLB.FFY' if bank == 'G' else 'CLB.FFX'
                    if bank == 'G':
                        self.field(key, 'CLB.MUX_DY', 'G')
                    self.field(key, ff+'_SRVAL', init)
                    self.field(key, ff+'_CLK_INV', edge)
                else:
                    self.field(key, 'CLB.K' if classic else bel+'.CK', edge)
                if fabric.series4:
                    self.field(key, ff+'_EC_ENABLE', ce is not None)
                    self.field(key, ff+'_SR_ENABLE', rst is not None)
                elif fabric.series3:
                    self.field(key, 'CLB.EC_ENABLE', ce is not None)
                    self.field(key, 'CLB.RD_ENABLE', rst is not None)
                elif classic:
                    require(ce is None, 'unmapped clock enable')
                    self.field(key, 'CLB.MUX_RES', 'D' if rst is not None else 'TIE_0')
                else:
                    self.field(key, bel+'.CE_ENABLE', ce is not None)
                    self.field(key, bel+'.CLR_ENABLE', rst is not None)
                for p, n in [('CK', clk), ('CE', ce), ('CLR', rst)]:
                    if n is not None:
                        self.sinks[n].append(self.pin(key, bel, p))
            for i, n in enumerate(inputs):
                index = 4 if direct_d or (x in forced and bank == 'G' and i == 1) else i+1
                self.sinks[n].append(self.pin(key, bel, f'F{index}'))
        for n in self.sinks:
            require(n in self.sources, f'undriven signal {n}')

    def pack_h(self, luts, regs, sites, module):
        """Feed a two- or three-input LUT from two private children and C1."""
        users = Counter(n for inputs, _ in luts.values() for n in inputs)
        users.update(n for reg in regs.values() for n in reg[:4])
        users.update(self.sinks.keys())
        users.update(n for bits in adders(module).values() for a, b, _, _ in bits for n in (a, b))
        for out in list(luts):
            if out not in luts:
                continue
            args, truth = luts[out]
            if len(args) not in (2, 3):
                continue
            children = [n for n in args if n in luts and users[n] == 1]
            if len(children) < 2 or not sites:
                continue
            f, g = children[:2]
            external = next((n for n in args if n not in (f, g)), None)
            key = min(sites, key=lambda k: abs(k[0]-self.fabric.w//2)+abs(k[1]-self.fabric.h//2))
            sites.remove(key)
            for bank, net in [('F', f), ('G', g)]:
                inputs, lut = luts.pop(net)
                self.cells[key, 'CLB' if bank == 'F' else 'CLBG'] = net, None, inputs, lut, None, None, None
                table = sum(((lut >> (i % (1 << len(inputs)))) & 1) << i for i in range(16))
                self.field(key, 'CLB.'+bank, table)
                for i, n in enumerate(inputs):
                    self.sinks[n].append(self.pin(key, 'CLB', bank+str(i+1)))
            if external is not None:
                self.sinks[external].append(self.pin(key, 'CLB', 'C1'))
            self.cells[key, 'H'] = out
            self.h_luts += 1
            order = [g, external, f]
            pattern = 0
            for address in range(8):
                index = sum(((address >> order.index(n)) & 1) << i for i, n in enumerate(args))
                pattern |= ((truth >> index) & 1) << address
            self.field(key, 'CLB.H', pattern)
            self.field(key, 'CLB.MUX_X', 'H')
            self.drive(out, self.pin(key, 'CLB', 'X'))
            del luts[out]

    def drive(self, net, node):
        require(net not in self.sources, f'multiple drivers on signal {net}')
        self.sources[net] = node

    def pin(self, key, bel, port):
        if bel == 'CLBG':
            bel = 'CLB'
            port = 'G'+port[1:] if port.startswith('F') else {'X':'Y', 'Q':'YQ'}.get(port, port)
        if self.fabric.series4 and bel == 'CLB':
            port = {'Q': 'XQ', 'CK': 'K', 'CLR': 'C3', 'CE': 'C4'}.get(port, port)
        elif self.fabric.classic and bel == 'CLB':
            port = {'Q': 'Y', 'CK': 'K', 'CLR': 'RD' if self.fabric.series3 else 'D',
                    'CE': 'EC', 'F1': 'A', 'F2': 'B', 'F3': 'C', 'F4': 'D'}.get(port, port)
        return self.fabric.wire(key, self.fabric.tiles[key][1]['pins'][bel+'.'+port])

    def field(self, key, name, value):
        self.words[key] = set_field(self.words[key], self.fabric.tiles[key][1]['fields'][name], value)


def route(mapping, *, retry=False):
    if not retry and getattr(mapping.fabric, 'xl', False):
        mapping.fabric.expand_graph(mapping.cells)
    graph = mapping.fabric.graph
    history = Counter()
    weight = 2 if len(mapping.cells) > 24 and not retry and not mapping.spread_feedback else 1
    nets = sorted(mapping.sinks, key=lambda n: (n not in mapping.clocks, -len(mapping.sinks[n])))
    for iteration in range(16):
        direct = 0
        used = Counter()
        settings = []
        for net in nets:
            tree = {mapping.sources[net]: None}
            clock = net in mapping.clocks
            # Reuse a shortest-path tree for high-fanout global clocks.
            # Each edge is programmed only on first use by a requested sink.
            global_tree = clock and len(mapping.sinks[net]) > 8
            if global_tree:
                parents = {}
                queue = [(0, 0, mapping.sources[net])]
                distance = dict.fromkeys(tree, 0)
            for sink in mapping.sinks[net]:
                if sink in tree:
                    continue
                if not global_tree:
                    parents = {}
                    queue = sorted((0, 0, n) for n in tree)
                    distance = dict.fromkeys(tree, 0)
                while sink not in parents or not global_tree:
                    if not queue:
                        raise ValueError(f'no route from {mapping.sources[net]} to {sink}')
                    _, cost, node = heappop(queue)
                    if node == sink:
                        break
                    if distance[node] != cost:
                        continue
                    for target, key, mask, bits in graph.get(node, ()):
                        if target in tree:
                            continue
                        if not clock and target[2].startswith('GCLK'):
                            continue
                        new = cost + 1 + history[target] + (10+iteration*4)*used[target]
                        if new < distance.get(target, 10**9):
                            distance[target] = new
                            parents[target] = node, key, mask, bits
                            estimate = 0 if clock else abs(target[0]-sink[0])+abs(target[1]-sink[1])
                            heappush(queue, (new+weight*estimate, new, target))
                while sink not in tree:
                    tree[sink] = None
                    target = sink
                    sink, key, mask, bits = parents[sink]
                    if sink[2].startswith('OUT_CLB_') and target[2].startswith('IMUX_CLB_'):
                        direct += 1
                    if mask:
                        settings.append((key, mask, bits))
            used.update(tree.keys())
        conflicts = [n for n, count in used.items() if count > 1]
        if not conflicts:
            mapping.direct = direct
            mapping.doubles = sum(node[2].startswith('DOUBLE_') for node in used)
            for key, mask, bits in settings:
                mapping.words[key] = (mapping.words[key] & ~mask) | bits
            return len(settings), iteration+1
        for n in conflicts:
            history[n] += 8
    if weight > 1:
        # A less aggressive distance estimate can escape congestion around
        # long lines without changing placement or the decoder's labels.
        pips, iterations = route(mapping, retry=True)
        return pips, iterations+16
    raise ValueError('routing congestion did not converge')


def target(args, db=None):
    part = args.device.upper()
    if db is None:
        db = database(part)
    if part not in db['parts']:
        code, _, suffix = part.partition('-')
        part = next((pair for pair, info in db['parts'].items()
                     if pair.startswith(code+'-') and suffix in info.get('orders', ())), None)
        require(part, 'unsupported device, package or order code')
    pins = constraints(args.pcf.read_text(encoding='utf-8-sig'), db['parts'][part])
    if db['parts'][part]['family'].startswith(('xc4', 'spartan')):
        from open_xc4k_4000 import Series4
        fabric = Series4(db, part)
    elif db['parts'][part]['family'] != 'xc5200':
        from open_xc4k_2000 import Classic
        from open_xc4k_3000 import Series3
        fabric = (Classic if db['parts'][part]['splits'] else Series3)(db, part)
    else:
        fabric = Fabric(db, part)
    family = fabric.info['family']
    tables = db if family == 'xc5200' else db[family]
    fabric.database_url = tables['url']
    fabric.database_sha256 = tables['sha256']
    return part, pins, fabric


def encode(fabric, words):
    frames = fabric.payload(words)
    if fabric.series4:
        from open_xc4k_4000 import serial4
        return serial4(fabric.height, frames)
    if fabric.classic:
        from open_xc4k_2000 import serial
        return serial(fabric.height, frames, fabric.series3)
    return frame_image(fabric.height, frames)


# Data-sheet CLB switching guidelines, ns except FTOG (MHz).
# Each row is TCKO, TILO, TICK, TECCK, FTOG, TOPCY, TBYP+TNET, TSUM.
# The original XC4000E and Spartan tables do not separate TNET.
SHEETS = {
    'xc4': ('https://www.asc.ohio-state.edu/physics/cms/cfeb/datasheets/xc4000e.pdf',
            '0955c4220cbbb8be701f1a3484c0c261a7b7e5a694e93c886cc3e32eb1b49da1'),
    'xc5': ('https://media.digikey.com/pdf/data%20sheets/xilinx%20pdfs/XC5200.pdf',
            '47b401fc1bb36578f334eea5458ada5ce5d9598cea3a80d78fe2669d56af4b99'),
    'sp': ('https://media.digikey.com/pdf/data%20sheets/xilinx%20pdfs/Spartan%20and%20Spartan-XL%20Families.pdf',
           '678a103f3f602318e2499c070c6802e2d7674bcd0698e185a81d520d50e1aa9b'),
}
DELAYS = {
    'xc5200': ('xc5', 47, {
        '6': (5.8, 5.6, 2.3, 1.6, 83), '5': (4.9, 4.6, 1.8, 1.2, 83),
        '4': (4.0, 3.8, 1.4, .9, 83), '3': (4.0, 3.0, 1.3, .9, 83)}),
    'xc4000e': ('xc4', 96, {
        '4': (3.7, 2.7, 4., 4., 111, 3.2, 1., 3.8),
        '3': (2.8, 2., 3., 3., 125, 2.6, .7, 3.3),
        '2': (2.8, 1.6, 2.4, 2.6, 125, 2.1, .6, 2.6),
        '1': (1.9, 1.3, 1.8, 2., 166, 1.7, .5, 1.8)}),
    'xc4000ex': ('xc4', 82, {
        '4': (2.2, 2.2, 1.3, 1.2, 143, 2.5, .78, 3.0),
        '3': (1.9, 1.8, 1.1, 1., 166, 2.2, .65, 2.6),
        '2': (1.7, 1.5, 1.1, .9, 166, 1.9, .55, 2.2)}),
    'xc4000xl': ('xc4', 68, {
        '3': (2.1, 1.6, 1.1, 1., 166, 2.7, .58, 2.8),
        '2': (1.9, 1.5, 1., .9, 179, 2.3, .51, 2.6),
        '1': (1.6, 1.3, .9, .8, 200, 2., .45, 2.4),
        '09': (1.5, 1.2, .8, .7, 217, 1.6, .38, 1.7),
        '08': (1.4, 1.1, .8, .7, 238, 1.6, .38, 1.5)}),
    'spartan': ('sp', 44, {
        '3': (2.8, 1.6, 2.4, 2.6, 125, 2.1, .6, 2.6),
        '4': (2.1, 1.2, 1.8, 2., 166, 1.7, .5, 2.)}),
    'spartanxl': ('sp', 55, {
        '4': (1.4, 1.1, .7, None, 217), '5': (1.2, 1., .6, None, 250)}),
}


def timing_report(part, code, mapping, module):
    """Estimate synchronous setup paths in the logic only, without wire RC."""
    device, package = part.split('-')
    info = mapping.fabric.info
    family = info['family']
    if device.startswith('XCS') and family == 'xc4000e':
        family = 'spartan'
    elif family == 'xc4000ex' and device.endswith('XL'):
        family = 'xc4000xl'
    report = dict(source=None, estimated_mhz=None, scope='logic only',
                  excludes=['general routing', 'IOB and board delays', 'clock skew', 'hold',
                            'asynchronous controls', 'clock domain crossings'])
    def unavailable(reason):
        return dict(report, reason=reason)
    if family not in DELAYS or (family == 'xc4000e' and not device.endswith('E')):
        return unavailable('no supported delay table for this model')
    sheet, page, grades = DELAYS[family]
    report.update(source=SHEETS[sheet][0], sha256=SHEETS[sheet][1], pdf_page=page)
    grade = (code.split('-')[1][:-len(package)-1] if code != part else
             next((g for g in grades if g in info['speeds']), None))
    if grade not in grades:
        return unavailable('no matching speed grade')
    report.update(speed=grade, grade_selection='order code' if code != part else 'slowest listed')
    tcko, tilo, tick, tec, ftog, *carry = grades[grade]
    luts, regs, _ = unpack(module)
    if not regs:
        return unavailable('no register endpoints')
    if len(mapping.clocks) > 1 or mapping.rams:
        return unavailable('multiple clock domains or RAM')
    if mapping.carry_bits and not carry:
        return unavailable('no dedicated carry timing for this grade')
    if tec is None and any(r[2] is not None for r in regs.values()):
        return unavailable('no clock enable setup value for this grade')
    # Each entry keeps the longest arrival for each launch edge. Primary
    # inputs arrive at time zero. A cross-edge path gets half a cycle.
    arcs = {n: [(a, tilo) for a in args] for n, (args, _) in luts.items()}
    for bits in adders(module).values():
        topcy, bypass, tsum = carry
        ci = '0'
        for i, (a, b, out, co) in enumerate(bits):
            arcs[out] = [(a, tilo), (b, tilo), (ci, tsum)]
            arcs[co] = [(a, topcy), (b, topcy), (ci, bypass if i%2 else 0.)]
            ci = co
    for (_, slot), net in mapping.cells.items():
        if slot == 'COUT':
            arcs[net] = [(n, delay+tilo+carry[0]) for n, delay in arcs[net]]
    arrivals = {q: {r[4]: (tcko, q)} for q, r in regs.items()}

    def arrive(net):
        if net not in arcs:
            return arrivals.get(net, {None: (0., net)})
        if net not in arrivals:
            result = {}
            for src, delay in arcs[net]:
                for edge, (t, start) in arrive(src).items():
                    if edge not in result or result[edge][0] < t+delay:
                        result[edge] = t+delay, start
            arrivals[net] = result
        return arrivals[net]

    period = 1000/ftog
    critical = dict(limit='FTOG')
    for (_, slot), cell in mapping.cells.items():
        if slot in ('CIN', 'COUT', 'RAM', 'H') or cell[1] is None:
            continue
        x, q, inputs, _, _, ce, _ = cell
        checks = [(n, tick, 'D') for n in inputs]
        if x in arcs and x not in luts:
            checks.append((arcs[x][2][0], carry[2]+tick, 'carry'))
        if ce is not None:
            checks.append((ce, tec, 'enable'))
        for net, setup, pin in checks:
            for edge, (t, start) in arrive(net).items():
                half = edge is not None and edge != regs[q][4]
                delay = (t+setup)*(2 if half else 1)
                if delay > period:
                    period = delay
                    critical = dict(launch=start, capture=q, pin=pin, half_cycle=half)
    return dict(report, estimated_mhz=round(1000/period, 3), period_ns=round(period, 5),
                critical=critical, input_arrival_ns=0, duty_cycle=0.5)



def build(args, db=None):
    start = perf_counter()
    require(not args.out.exists(), 'output directory already exists')
    part, pins, fabric = target(args, db)
    startup = perf_counter()-start
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        module = synthesize(args, directory)
        mapping = Mapping(fabric, module, pins)
        routing = perf_counter()
        pips, iterations = route(mapping)
        routing = perf_counter()-routing
        image = encode(fabric, mapping.words)
        from open_xc4k_decode import verify
        verify(fabric, image, module, pins, mapping.cells, args.yosys, directory)
    timing = timing_report(part, args.device.upper(), mapping, module)
    mhz = getattr(args, 'mhz', None)
    if mhz is not None:
        require(math.isfinite(mhz) and mhz > 0, 'MHz target must be finite and positive')
        require(timing['estimated_mhz'] is not None, 'timing unavailable: '+timing.get('reason', ''))
        require(timing['estimated_mhz'] >= mhz, f'logic-only timing target {mhz} MHz not met')
        timing['target_mhz'] = mhz
    family = fabric.info['family']
    summary = dict(part=args.device.upper(), device_package=part, family=family.upper(),
                   sha256=hashlib.sha256(image).hexdigest(),
                   timing=timing, estimated_mhz=timing['estimated_mhz'],
                   database_sha256=fabric.database_sha256, database_url=fabric.database_url,
                   pins=pins, ios=len(pins), clocks=len(mapping.clocks),
                   luts=sum(bel not in ('CIN', 'RAM') for key, bel in mapping.cells),
                   h_luts=mapping.h_luts, carry_bits=mapping.carry_bits, lut_rams=mapping.rams,
                   registers=mapping.registers, tristates=mapping.tristates,
                   direct_arcs=mapping.direct, double_wires=mapping.doubles,
                   pips=pips, iterations=iterations, frames=fabric.frames, bytes=len(image),
                   startup_s=round(startup, 5), routing_s=round(routing, 5),
                   total_s=round(perf_counter()-start, 5), verified=True, hardware_verified=False)
    if summary['part'] != part:
        device = part.split('-')[0]
        sheet, page = (('sp', 81) if device.startswith('XCS') else ('xc5', 72) if device.startswith('XC52')
                       else ('xc4', 147 if device.endswith('XL') else 148))
        summary['order_source'] = dict(url=SHEETS[sheet][0], sha256=SHEETS[sheet][1], pdf_page=page)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as stage:
        publish = Path(stage)/'result'
        publish.mkdir()
        (publish/'summary.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8')
        (publish/'design.bin').write_bytes(image)
        require(not args.out.exists(), 'output directory already exists')
        publish.rename(args.out)
    return summary


def arguments(description, readback=False):
    parser = argparse.ArgumentParser(description=description)
    for name in ('device', 'top', 'yosys'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument('--source', type=Path, action='append', required=True)
    parser.add_argument('--pcf', type=Path, required=True)
    parser.add_argument('--image' if readback else '--out', type=Path, required=True)
    if not readback:
        parser.add_argument('--mhz', type=float, help='minimum estimated logic-only MHz (excludes routing)')
    args = parser.parse_args()
    if Path(args.yosys).is_file():
        args.yosys = str(Path(args.yosys).resolve())
    return args


def main():
    args = arguments(__doc__)
    try:
        print(json.dumps(build(args)))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'open_xc4k: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
