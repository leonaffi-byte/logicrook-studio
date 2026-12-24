# SPDX-License-Identifier: MPL-2.0
"""Readback mutation tests for XC4000 logic, control and memory modes."""
import argparse
from pathlib import Path
import tempfile

from open_xc4k import Mapping, build, encode, route, synthesize, target
from open_xc4k_decode import decode, unframe, verify
from open_xc4k_sweep import spread


def check_modes(yosys, db):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        args = argparse.Namespace(device='XC4005E-PC84', top='top', yosys=yosys,
                                  source=[work/'top.v'], pcf=work/'top.pcf', out=work/'out')

        def compile_case(part, rtl, ports, bound=None):
            args.device = part
            args.source[0].write_text('module top('+rtl+' endmodule\n', encoding='ascii')
            info = db['parts'][part]
            pins = dict(zip(ports.split(), bound or info['pins']))
            args.pcf.write_text(''.join(f'set_io {name} {pin}\n' for name, pin in pins.items()))
            _, _, fabric = target(args, db)
            module = synthesize(args, work)
            mapping = Mapping(fabric, module, pins)
            route(mapping)
            image = encode(fabric, mapping.words)
            verify(fabric, image, module, pins, mapping.cells, yosys, work)

            def corrupt(key, *names):
                tile = fabric.tiles[key][1]
                for name in names:
                    field = tile['fields'].get(name) or tile['mux'][name]
                    words = mapping.words.copy()
                    words[key] ^= 1 << (abs(field[0][0])-1)
                    bad = encode(fabric, words)
                    unframe(fabric, bad)
                    try:
                        decode(fabric, bad, pins, module, mapping.cells)
                    except ValueError:
                        continue
                    raise AssertionError(f'accepted corrupt {part} {key} {name}')
            return mapping, corrupt

        part = 'XC4005E-PC84'
        pins = spread(db['parts'][part])
        bound = list(pins.values())
        mapping, corrupt = compile_case(part,
            'input clk,a,b,en,rst,output reg q=1,output reg y); '
            'always @(negedge clk or posedge rst) if(rst) q<=1; else if(en) q<=b; '
            'always @(posedge a) y<=q;', 'clk a b en rst q y',
            bound+[next(p for p in db['parts'][part]['pins'] if p not in bound)])
        assert len(mapping.clocks) == 2
        for key, bel in mapping.cells:
            corrupt(key, 'CLB.FFX_CLK_INV', 'CLB.FFX_SRVAL', 'CLB.FFX_EC_ENABLE',
                    'CLB.FFX_SR_ENABLE', 'IMUX_CLB_K')

        mapping, corrupt = compile_case('XC4003H-PG191',
            "input a,b,e,output x,y); assign x=e?a:1'bz; assign y=e?b:1'bz;",
            'a b e x y', ['A2','A3','A6','A4','A5'])
        key, _ = mapping.fabric.pad('A4')
        assert len(mapping.sinks[next(n for n, nodes in mapping.sinks.items()
                                      if nodes[0][-1] == 'IMUX_IO_T[1]')]) == 2
        corrupt(key, 'IMUX_IO_T[1]', 'IMUX_HIO_T[2]', 'IMUX_HIO_T[3]', 'HIO[2].T')

        for dual in (False, True):
            rtl = ('input clk,we,d,input [3:0] a,output q'+(',input [3:0] b,output p' if dual else '')+
                   "); reg mem [0:15]; initial mem[7]=1; always @(negedge clk) if(we) mem[a]<=d; "
                   'assign q=mem[a];'+('assign p=mem[b];' if dual else ''))
            ports = 'clk we d a[0] a[1] a[2] a[3] q'+(' b[0] b[1] b[2] b[3] p' if dual else '')
            mapping, corrupt = compile_case(part, rtl, ports)
            assert mapping.rams == 1
            key = next(k for k, b in mapping.cells if b == 'RAM')
            corrupt(key, 'CLB.F', 'CLB.F_RAM_ENABLE', 'CLB.RAM_SYNC_ENABLE',
                    'CLB.RAM_DP_ENABLE', 'CLB.RAM_CLK_INV', 'CLB.RAM_DIMS',
                    'CLB.MUX_DIN', 'CLB.MUX_SR', 'IMUX_CLB_C3', 'IMUX_CLB_C2')
            if dual:
                corrupt(key, 'CLB.G', 'CLB.G_RAM_ENABLE', 'IMUX_CLB_G1')

        mapping, corrupt = compile_case(part,
            "input clk,output q); reg [31:0] s; always @(posedge clk) s<=s+1'b1; assign q=s[31];",
            'clk q', [pins['clk'], pins['q']])
        assert mapping.carry_bits == 32
        seed = next(k for k, b in mapping.cells if b == 'CIN')
        tap = next(k for k, b in mapping.cells if b == 'COUT')
        corrupt(seed, 'CLB.CARRY_FGEN', 'CLB.CARRY_GPROP', 'IMUX_CLB_G2')
        corrupt(tap, 'CLB.F', 'IMUX_CLB_F4')
        corrupt((seed[0], seed[1]+1), 'CLB.F', 'CLB.G', 'CLB.MUX_DY', 'CLB.FFY_CLK_INV',
                'CLB.FFY_SRVAL', 'CLB.FFY_SR_ENABLE', 'CLB.FFY_EC_ENABLE', 'CLB.MUX_CIN',
                'CLB.CARRY_ADDSUB', 'CLB.CARRY_FGEN', 'CLB.CARRY_FPROP', 'CLB.CARRY_GPROP',
                'CLB.CARRY_OP2_ENABLE', 'IMUX_CLB_G2', 'IMUX_CLB_F4')

        mapping, corrupt = compile_case(part,
            'input [7:0] a,input b,output q); assign q=b?(^a[3:0]):(^a[7:4]);',
            ' '.join([f'a[{i}]' for i in range(8)]+['b','q']))
        assert mapping.h_luts == 1
        key = next(k for k, b in mapping.cells if b == 'H')
        corrupt(key, 'CLB.H', 'CLB.MUX_X', 'CLB.MUX_H0', 'CLB.MUX_H1', 'CLB.MUX_H2')

        args.source[0].write_text('module top(input clk,rst,output reg q=0); '
                                  'always @(posedge clk or posedge rst) if(rst) q<=1; else q<=~q; endmodule')
        args.pcf.write_text(''.join(f'set_io {n} {pins[n]}\n' for n in ('clk','rst','q')))
        try:
            build(args, db)
        except ValueError as exc:
            assert 'power-up conflicts' in str(exc) and not args.out.exists()
        else:
            raise AssertionError('accepted incompatible power-up and set')
        args.source[0].write_text('module top(input clk,output reg q); always @(posedge clk) q<=~q; endmodule')
        args.pcf.write_text(f"set_io clk {pins['clk']}\nset_io q {pins['q']}\n")
        for code, mhz in [('XC4005E-1PC84I', 1), ('XC4005E-PC84', 5000),
                          ('XC4005E-PC84', float('nan')), ('XC4005E-PC84', -1)]:
            args.device, args.mhz = code, mhz
            try:
                build(args, db)
            except ValueError:
                assert not args.out.exists()
            else:
                raise AssertionError('unsupported order or frequency accepted')
        args.device, args.mhz = 'XC3042-PC84', 1
        old_pins = spread(db['parts'][args.device])
        args.pcf.write_text(f"set_io clk {old_pins['clk']}\nset_io q {old_pins['q']}\n")
        try:
            build(args, db)
        except ValueError as exc:
            assert 'timing unavailable' in str(exc) and not args.out.exists()
        else:
            raise AssertionError('accepted target without any timing data')
        args.pcf.write_text(f"set_io clk {pins['clk']}\nset_io q {pins['q']}\n")
        args.device, args.mhz = 'XC4005E-3PC84I', 10
        summary = build(args, db)
        assert summary['device_package'] == part and summary['estimated_mhz'] == 125
        assert summary['timing']['speed'] == '3'
