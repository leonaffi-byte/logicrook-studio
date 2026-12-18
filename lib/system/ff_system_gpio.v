// LogicRook system: up to 32 general pins. Each pin is an input until DIR makes it an output.
//   00 OUT     levels of the outputs
//   04 IN      levels at the pins, two clocks old
//   08 DIR     1 drives the pin
//   0C RISE    record rising edges of these pins
//   10 FALL    record falling edges of these pins
//   14 EVENTS  recorded edges. Writing 1 clears a bit. Any set bit is an interrupt
// With LEDS=1 the port `out` always drives, `pins` is unused and IN reads OUT back.
module ff_system_gpio #(
    parameter integer WIDTH=8,
    parameter [0:0] LEDS=0
)(
    input wire clk,
    input wire rst,
    input wire wb_cyc,
    input wire wb_stb,
    input wire wb_we,
    input wire [11:0] wb_adr,
    input wire [3:0] wb_sel,
    input wire [31:0] wb_dat_w,
    output reg [31:0] wb_dat_r,
    output reg wb_ack,
    output reg irq,
    inout wire [WIDTH-1:0] pins,
    output wire [WIDTH-1:0] out
);
    reg [WIDTH-1:0] level=0, dir=0;
    reg [WIDTH-1:0] rise, fall, events, meta, now, previous;
    wire [WIDTH-1:0] sampled;
    assign out=level;
    genvar g;
    generate if (LEDS) begin: leds
        assign sampled=level;
    end else begin: pads
        assign sampled=pins;
        for (g=0;g<WIDTH;g=g+1) begin: pad
            assign pins[g]=dir[g] ? level[g] : 1'bz;
        end
    end endgenerate

    wire access=wb_cyc && wb_stb && !wb_ack;
    wire write=access && wb_we;
    wire [31:0] lanes={{8{wb_sel[3]}},{8{wb_sel[2]}},{8{wb_sel[1]}},{8{wb_sel[0]}}};
    wire [WIDTH-1:0] set=wb_dat_w[WIDTH-1:0] & lanes[WIDTH-1:0], keep=~lanes[WIDTH-1:0];
    wire [WIDTH-1:0] clear=write && wb_adr==12'h014 ? set : {WIDTH{1'b0}};
    always @(posedge clk) begin
        meta <= sampled;
        now <= meta;
        previous <= now;
        wb_ack <= access && !rst;
        wb_dat_r <= 32'd0;
        case (wb_adr)
            12'h000: wb_dat_r[WIDTH-1:0] <= level;
            12'h004: wb_dat_r[WIDTH-1:0] <= now;
            12'h008: wb_dat_r[WIDTH-1:0] <= dir;
            12'h00C: wb_dat_r[WIDTH-1:0] <= rise;
            12'h010: wb_dat_r[WIDTH-1:0] <= fall;
            12'h014: wb_dat_r[WIDTH-1:0] <= events;
            default: ;
        endcase
        if (rst) begin
            level <= 0;
            dir <= 0;
            rise <= 0;
            fall <= 0;
            events <= 0;
            irq <= 0;
        end else begin
            events <= (events & ~clear) | (now & ~previous & rise) | (~now & previous & fall);
            irq <= events!=0;
            if (write) case (wb_adr)
                12'h000: level <= (level & keep) | set;
                12'h008: dir <= (dir & keep) | set;
                12'h00C: rise <= (rise & keep) | set;
                12'h010: fall <= (fall & keep) | set;
                default: ;
            endcase
        end
    end
endmodule

// SPDX-License-Identifier: ISC
// ISC License
//
// Copyright (c) 2026 the ice40opt contributors
//
// Permission to use, copy, modify, and/or distribute this software for any
// purpose with or without fee is hereby granted, provided that the above
// copyright notice and this permission notice appear in all copies.
//
// THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
// WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
// MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
// ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
// WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
// ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
// OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
