// LogicRook system: 1 to 8 pulse-width outputs with a shared period.
//   00 PERIOD        clocks per period
//   04 LEVEL0 to 20  LEVEL7: clocks per period that the output is high. PERIOD or more is always
//   24 WRAPPED       bit 0 is set at the start of every period, also the interrupt. Writing 1 clears it
// New values take effect at the start of a period, so no pulse is cut short.
module ff_system_pwm #(
    parameter integer CHANNELS=1,
    parameter integer BITS=8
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
    output reg [CHANNELS-1:0] pins
);
    initial pins=0;
    wire access=wb_cyc && wb_stb && !wb_ack;
    wire write=access && wb_we;
    wire [31:0] lanes={{8{wb_sel[3]}},{8{wb_sel[2]}},{8{wb_sel[1]}},{8{wb_sel[0]}}};
    wire [BITS-1:0] set=wb_dat_w[BITS-1:0] & lanes[BITS-1:0], keep=~lanes[BITS-1:0];
    reg [BITS-1:0] period, period_now, count;
    reg [BITS*CHANNELS-1:0] level, level_now;
    wire last={1'b0,count}+1'b1>={1'b0,period_now};
    integer c;
    always @(posedge clk) begin
        wb_ack <= access && !rst;
        wb_dat_r <= 32'd0;
        if (wb_adr==0) wb_dat_r[BITS-1:0] <= period;
        if (wb_adr==12'h024) wb_dat_r[0] <= irq;
        for (c=0;c<CHANNELS;c=c+1) if (wb_adr==4*c+4) wb_dat_r[BITS-1:0] <= level[BITS*c +: BITS];
        if (rst) begin
            period <= {BITS{1'b1}};
            period_now <= {BITS{1'b1}};
            level <= 0;
            level_now <= 0;
            count <= 0;
            pins <= 0;
            irq <= 0;
        end else begin
            if (write && wb_adr==0) period <= (period & keep) | set;
            for (c=0;c<CHANNELS;c=c+1) begin
                if (write && wb_adr==4*c+4) level[BITS*c +: BITS] <= (level[BITS*c +: BITS] & keep) | set;
                pins[c] <= count<level_now[BITS*c +: BITS];
            end
            if (write && wb_adr==12'h024 && wb_sel[0] && wb_dat_w[0]) irq <= 0;
            count <= count+1'b1;
            if (last) begin
                count <= 0;
                period_now <= period;
                level_now <= level;
                irq <= 1;
            end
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
