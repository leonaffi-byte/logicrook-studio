// LogicRook system: a serial port, 8 data bits, no parity, 1 stop bit.
//   00 DATA     write sends a byte if STATUS bit 0 is set, else it is lost
//               read takes a received byte, or bit 31 is set when there is none
//   04 STATUS   0 ready to send, 1 byte received, 2 a byte was lost because 8 were waiting,
//               3 a byte had no stop bit, 4 everything was sent. Writing 1 clears bits 2 and 3
//   08 DIVIDER  clocks per bit, 8 to 65535
//   0C IRQ_ON   interrupt while 0 a byte is received, 1 it is ready to send
module ff_system_uart #(
    parameter [15:0] DIVIDER=16'd104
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
    input wire rx,
    output reg tx
);
    initial tx=1;
    wire access=wb_cyc && wb_stb && !wb_ack;
    wire write=access && wb_we;
    reg [15:0] divider;
    reg [1:0] irq_on;
    wire [15:0] bit_clocks=divider<8 ? 16'd8 : divider;

    // ---- sender: one byte on the line and one waiting
    reg [7:0] waiting;
    reg full;
    reg [8:0] shift;
    reg [3:0] left;
    reg [15:0] tx_count;
    // ---- receiver
    reg meta, line, broken;
    reg [7:0] got;
    reg [3:0] rx_left;
    reg [15:0] rx_count;
    reg [7:0] buffer [0:7];
    reg [3:0] put, take;
    reg lost, bad;
    wire available=put!=take;
    wire [7:0] next=buffer[take[2:0]];
    always @(posedge clk) begin
        meta <= rx;
        line <= meta;
        wb_ack <= access && !rst;
        case (wb_adr)
            12'h000: wb_dat_r <= available ? {24'd0,next} : 32'h80000000;
            12'h004: wb_dat_r <= {27'd0,left==0 && !full,bad,lost,available,!full};
            12'h008: wb_dat_r <= {16'd0,divider};
            12'h00C: wb_dat_r <= {30'd0,irq_on};
            default: wb_dat_r <= 32'd0;
        endcase
        if (rst) begin
            divider <= DIVIDER;
            irq_on <= 0;
            irq <= 0;
            full <= 0;
            left <= 0;
            tx <= 1;
            rx_left <= 0;
            broken <= 0;
            put <= 0;
            take <= 0;
            lost <= 0;
            bad <= 0;
        end else begin
            irq <= (irq_on[0] && available) || (irq_on[1] && !full);
            if (write) case (wb_adr)
                12'h000: if (!full && wb_sel[0]) begin
                    waiting <= wb_dat_w[7:0];
                    full <= 1;
                end
                12'h004: if (wb_sel[0]) begin
                    if (wb_dat_w[2]) lost <= 0;
                    if (wb_dat_w[3]) bad <= 0;
                end
                12'h008: begin
                    if (wb_sel[0]) divider[7:0] <= wb_dat_w[7:0];
                    if (wb_sel[1]) divider[15:8] <= wb_dat_w[15:8];
                end
                12'h00C: if (wb_sel[0]) irq_on <= wb_dat_w[1:0];
                default: ;
            endcase
            if (access && !wb_we && wb_adr==0 && available) take <= take+1'b1;

            if (left==0) begin
                if (full) begin
                    tx <= 0;
                    shift <= {1'b1,waiting};
                    left <= 10;
                    tx_count <= bit_clocks-1'b1;
                    full <= 0;
                end
            end else if (tx_count!=0) tx_count <= tx_count-1'b1;
            else begin
                tx <= shift[0];
                shift <= {1'b1,shift[8:1]};
                left <= left-1'b1;
                tx_count <= bit_clocks-1'b1;
            end

            if (rx_left==0) begin
                // After a missing stop bit, wait until the line is idle again.
                if (line) broken <= 0;
                else if (!broken) begin
                    rx_left <= 10;
                    rx_count <= bit_clocks>>1;
                end
            end else if (rx_count!=0) rx_count <= rx_count-1'b1;
            else begin
                rx_count <= bit_clocks-1'b1;
                rx_left <= rx_left-1'b1;
                if (rx_left==10) begin
                    if (line) rx_left <= 0;
                end else if (rx_left!=1) got <= {line,got[7:1]};
                else if (!line) begin
                    bad <= 1;
                    broken <= 1;
                end else if (put-take==8) lost <= 1;
                else begin
                    buffer[put[2:0]] <= got;
                    put <= put+1'b1;
                end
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
