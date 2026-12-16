// Measure clocks between event strobes. Ignore the first strobe. Saturate long intervals.
module event_period(
    input wire clk,
    input wire rst,
    input wire strobe,
    output reg [15:0] period,
    output reg valid
);
    reg started;
    reg [15:0] elapsed;
    always @(posedge clk) begin
        if (rst) begin
            elapsed <= 0;
            started <= 0;
            period <= 0;
            valid <= 0;
        end else begin
            valid <= strobe && started;
            if (strobe) begin
                if (started) period <= elapsed;
                started <= 1;
                elapsed <= 1;
            end else if (!(&elapsed)) elapsed <= elapsed + 1'b1;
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
