// Count zeros before the most significant set bit. Return 16 on zero.
module leading_zeros(
    input wire [15:0] word_in,
    output wire [4:0] count
);
    integer i;
    reg [4:0] result;
    always @* begin
        result = 16;
        for (i=0; i<16; i=i+1)
            if (word_in[i]) result = 15-i;
    end
    assign count = result;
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
