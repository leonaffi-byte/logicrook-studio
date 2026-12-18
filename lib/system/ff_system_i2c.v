// LogicRook system: I2C master, one byte per command, so any transfer can be built from them.
//   00 DATA     write the byte to send, read the byte that came in
//   04 COMMAND  write. 0 start condition, 1 send DATA, 2 receive a byte, 3 acknowledge it,
//               4 stop condition. Several bits run in this order. Ignored while busy
//   08 STATUS   0 busy, 1 the device acknowledged, 2 the clock line was stuck low,
//               3 command done, also the interrupt. Writing 1 clears bit 3
//   0C QUARTER  clocks per quarter of a bit, at least 4
// Devices may stretch the clock. After 2^20 clocks the command ends with bit 2 set.
module ff_system_i2c #(
    parameter [15:0] QUARTER=16'd30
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
    inout wire scl,
    inout wire sda
);
    reg pull_scl=0, pull_sda=0;
    assign scl=pull_scl ? 1'b0 : 1'bz;
    assign sda=pull_sda ? 1'b0 : 1'bz;
    wire access=wb_cyc && wb_stb && !wb_ack;
    wire write=access && wb_we;
    localparam [1:0] NONE=0, BEGIN=1, BITS=2, END=3;
    reg [1:0] step, part;
    reg [15:0] quarter, count;
    wire [15:0] quarter_clocks=quarter<4 ? 16'd4 : quarter;
    reg [20:0] patience;
    reg [7:0] to_send, in;
    reg [8:0] out;
    reg [3:0] left;
    reg send, receive, stop, acked, stuck, done;
    reg scl_meta, scl_now, sda_meta, sda_now;
    wire busy=step!=NONE;
    wire begin_command=write && wb_adr==12'h004 && wb_sel[0] && !busy && wb_dat_w[4:0]!=0;
    always @(posedge clk) begin
        scl_meta <= scl;
        scl_now <= scl_meta;
        sda_meta <= sda;
        sda_now <= sda_meta;
        wb_ack <= access && !rst;
        case (wb_adr)
            12'h000: wb_dat_r <= {24'd0,in};
            12'h008: wb_dat_r <= {28'd0,done,stuck,acked,busy};
            12'h00C: wb_dat_r <= {16'd0,quarter};
            default: wb_dat_r <= 32'd0;
        endcase
        if (rst) begin
            step <= NONE;
            pull_scl <= 0;
            pull_sda <= 0;
            quarter <= QUARTER;
            in <= 0;
            to_send <= 0;
            {acked,stuck,done,irq} <= 0;
        end else begin
            irq <= done;
            if (write) case (wb_adr)
                12'h000: if (wb_sel[0]) to_send <= wb_dat_w[7:0];
                12'h008: if (wb_sel[0] && wb_dat_w[3]) done <= 0;
                12'h00C: begin
                    if (wb_sel[0]) quarter[7:0] <= wb_dat_w[7:0];
                    if (wb_sel[1]) quarter[15:8] <= wb_dat_w[15:8];
                end
                default: ;
            endcase
            if (begin_command) begin
                {stop,receive,send} <= {wb_dat_w[4],wb_dat_w[2] && !wb_dat_w[1],wb_dat_w[1]};
                // Nine bits: eight of data, then the acknowledge of the side that received.
                out <= wb_dat_w[1] ? {to_send,1'b1} : {8'hff,!wb_dat_w[3]};
                step <= wb_dat_w[0] ? BEGIN : wb_dat_w[2:1]!=0 ? BITS : END;
                {part,patience,acked,stuck,done} <= 0;
                count <= quarter_clocks-1'b1;
                left <= 9;
            end else if (busy) begin
                // In part 1 the clock is released, and time counts only once it is high.
                if (part==1 && !scl_now) begin
                    count <= quarter_clocks-1'b1;
                    patience <= patience+1'b1;
                    if (patience[20]) begin
                        step <= NONE;
                        pull_scl <= 0;
                        pull_sda <= 0;
                        stuck <= 1;
                        done <= 1;
                    end
                end else if (count!=0) count <= count-1'b1;
                else begin
                    count <= quarter_clocks-1'b1;
                    part <= part+1'b1;
                    patience <= 0;
                end
                case (step)
                    BEGIN: case (part)
                        0: pull_sda <= 0;
                        1: if (!patience[20]) pull_scl <= 0;
                        2: pull_sda <= 1;
                        default: pull_scl <= 1;
                    endcase
                    BITS: case (part)
                        0: begin
                            pull_scl <= 1;
                            pull_sda <= !out[8];
                        end
                        1: pull_scl <= 0;
                        2: ;
                        default: pull_scl <= 1;
                    endcase
                    END: case (part)
                        0: begin
                            pull_scl <= 1;
                            pull_sda <= 1;
                        end
                        1: pull_scl <= 0;
                        default: pull_sda <= 0;
                    endcase
                    default: ;
                endcase
                if (part==1 && scl_now && count==0 && step==BITS) begin
                    if (left!=1) begin
                        if (receive) in <= {in[6:0],sda_now};
                    end else acked <= send && !sda_now;
                end
                if (part==3 && count==0) begin
                    if (step==BEGIN && (send || receive)) step <= BITS;
                    else if (step==BITS && left!=1) begin
                        left <= left-1'b1;
                        out <= {out[7:0],1'b1};
                    end else if (step!=END && stop) step <= END;
                    else begin
                        step <= NONE;
                        done <= 1;
                    end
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
