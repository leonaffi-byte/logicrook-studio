// Count hundredths, seconds and minutes as six packed BCD digits. Drive tick at 100 Hz.
module bcd_stopwatch(
    input wire clk,
    input wire rst,
    input wire tick,
    input wire run,
    output reg [23:0] time_bcd
);
    wire [7:0] ss = time_bcd[15:8];
    wire [7:0] mm = time_bcd[23:16];
    wire [7:0] next_ss = ss[3:0] == 9 ? ss + 7 : ss + 1;
    wire [7:0] next_mm = mm == 8'h59 ? 0 : mm[3:0] == 9 ? mm + 7 : mm + 1;
    wire [15:0] next_minutes_seconds = ss == 8'h59 ? {next_mm,8'd0} : {mm,next_ss};
    always @(posedge clk) begin
        if (rst) begin
            time_bcd <= 0;
        end else begin
            if (run && tick) begin
                if (time_bcd[3:0] != 9) time_bcd[3:0] <= time_bcd[3:0] + 1'b1;
                else begin
                    time_bcd[3:0] <= 0;
                    if (time_bcd[7:4] != 9) time_bcd[7:4] <= time_bcd[7:4] + 1'b1;
                    else begin
                        time_bcd[7:4] <= 0;
                        time_bcd[23:8] <= next_minutes_seconds;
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
