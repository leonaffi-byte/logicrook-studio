// Scan four packed hexadecimal digits with active-low anodes. Add a segment decoder after digit.
module digit_scanner(
    input wire clk,
    input wire rst,
    input wire [15:0] digits,
    input wire advance,
    output reg [3:0] an,
    output reg [3:0] digit
);
    reg [1:0] selected;
    always @(posedge clk) begin
        if (rst) begin
            an <= 4'hf;
            selected <= 0;
            digit <= 0;
        end else begin
            an <= ~(4'b1 << selected);
            digit <= digits[selected*4 +: 4];
            if (advance) selected <= selected + 1'b1;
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
