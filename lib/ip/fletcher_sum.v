// Fletcher-16 byte update with two modulo-255 sums. Initialize both to zero.
module fletcher_sum(
    input wire [7:0] a,
    input wire [7:0] b,
    input wire [7:0] data_in,
    output wire [7:0] next_a,
    output wire [7:0] next_b
);
    wire [8:0] sum_a = a + data_in;
    wire [8:0] sum_b = b + next_a;
    assign next_a = sum_a >= 255 ? sum_a - 255 : sum_a;
    assign next_b = sum_b >= 255 ? sum_b - 255 : sum_b;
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
