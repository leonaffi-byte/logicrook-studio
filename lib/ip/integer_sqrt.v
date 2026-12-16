// Floor square root of an unsigned 16-bit integer using eight radix-two stages.
module integer_sqrt(
    input wire [15:0] radicand,
    output wire [7:0] root
);
    integer i;
    reg [17:0] rem, acc;
    always @* begin
        rem = 0;
        acc = 0;
        for (i=7; i>=0; i=i-1) begin
            rem = {rem[15:0], radicand[2*i +: 2]};
            acc = acc << 1;
            if (rem >= (acc << 1) + 1) begin
                rem = rem - (acc << 1) - 1;
                acc = acc + 1;
            end
        end
    end
    assign root = acc[7:0];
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
