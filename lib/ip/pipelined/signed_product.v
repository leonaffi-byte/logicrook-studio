// Three registered stages, one signed product per cycle after filling.
// Decompose b as signed high byte times 256 plus unsigned low byte.
module signed_product(
    input wire clk,
    input wire signed [15:0] a, b,
    output reg signed [31:0] product
);
    reg signed [15:0] a_q, b_q;
    reg signed [23:0] upper, lower;
    always @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        upper <= a_q * $signed(b_q[15:8]);
        lower <= a_q * $signed({1'b0, b_q[7:0]});
        product <= $signed({upper, 8'b0}) + lower;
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
