// Four-sample moving average with zero history on reset. Unsigned samples.
module moving_average(
    input wire clk,
    input wire rst,
    input wire [11:0] sample,
    output reg [11:0] average
);
    reg [35:0] history;
    wire [13:0] total = sample + history[11:0] + history[23:12] + history[35:24];
    always @(posedge clk) begin
        if (rst) begin
            history <= 0;
            average <= 0;
        end else begin
            history <= {history[23:0],sample};
            average <= total[13:2];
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
