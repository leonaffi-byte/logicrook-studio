// LogicRook system: SPI master, 8 bits at a time, most significant bit first.
//   00 DATA     write starts a transfer, and is ignored during one. Read gives the byte that came in
//   04 STATUS   0 transfer running, 1 transfer done, also the interrupt. Writing 1 clears bit 1
//   08 CONTROL  0 CPHA, 1 CPOL, 2 select: 1 pulls cs_n low, 16 to 31 clocks per half period,
//               at least 4
// Change CONTROL only between transfers.
module ff_system_spi(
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
    output reg sck,
    output reg mosi,
    input wire miso,
    output reg cs_n
);
    initial begin
        sck=0;
        mosi=0;
        cs_n=1;
    end
    wire access=wb_cyc && wb_stb && !wb_ack;
    wire write=access && wb_we;
    reg phase, idle_level, busy, done;
    reg [15:0] half, count;
    wire [15:0] half_clocks=half<4 ? 16'd4 : half;
    reg [4:0] edges;
    reg [7:0] out, in;
    // The input takes two clocks to arrive, so it is stored two clocks after its edge.
    reg meta, line, sample, sample_late;
    always @(posedge clk) begin
        meta <= miso;
        line <= meta;
        wb_ack <= access && !rst;
        case (wb_adr)
            12'h000: wb_dat_r <= {24'd0,in};
            12'h004: wb_dat_r <= {30'd0,done,busy};
            12'h008: wb_dat_r <= {half,13'd0,!cs_n,idle_level,phase};
            default: wb_dat_r <= 32'd0;
        endcase
        sample <= 0;
        sample_late <= sample;
        if (sample_late) in <= {in[6:0],line};
        if (rst) begin
            {phase,idle_level,busy,done} <= 0;
            half <= 16'd8;
            cs_n <= 1;
            sck <= 0;
            mosi <= 0;
            in <= 0;
            irq <= 0;
        end else begin
            irq <= done;
            if (write && wb_adr==12'h004 && wb_sel[0] && wb_dat_w[1]) done <= 0;
            if (write && wb_adr==12'h008) begin
                if (wb_sel[0]) {cs_n,idle_level,phase} <= {!wb_dat_w[2],wb_dat_w[1:0]};
                if (wb_sel[2]) half[7:0] <= wb_dat_w[23:16];
                if (wb_sel[3]) half[15:8] <= wb_dat_w[31:24];
            end
            if (!busy) begin
                sck <= idle_level;
                if (write && wb_adr==0 && wb_sel[0]) begin
                    busy <= 1;
                    done <= 0;
                    edges <= 16;
                    count <= half_clocks-1'b1;
                    out <= wb_dat_w[7:0];
                    if (!phase) begin
                        mosi <= wb_dat_w[7];
                        out <= {wb_dat_w[6:0],1'b0};
                    end
                end
            end else if (count!=0) count <= count-1'b1;
            else if (edges==0) begin
                busy <= 0;
                done <= 1;
            end else begin
                count <= half_clocks-1'b1;
                edges <= edges-1'b1;
                sck <= !sck;
                // The first edge of each pair samples in phase 0 and shifts in phase 1.
                if (edges[0]==phase) sample <= 1;
                else if (edges!=1) begin
                    mosi <= out[7];
                    out <= {out[6:0],1'b0};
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
