// Convert an unsigned byte to three packed BCD digits with shift and add three.
module binary_to_bcd(
    input wire [7:0] binary,
    output wire [11:0] bcd
);
    integer i;
    reg [11:0] digits;
    always @* begin
        digits = 0;
        for (i=7; i>=0; i=i-1) begin
            if (digits[3:0] >= 5) digits[3:0] = digits[3:0] + 3;
            if (digits[7:4] >= 5) digits[7:4] = digits[7:4] + 3;
            digits = {digits[10:0], binary[i]};
        end
    end
    assign bcd = digits;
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
