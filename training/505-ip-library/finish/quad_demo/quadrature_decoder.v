// Decode synchronized A/B encoder phases. Count all edges and flag two-bit jumps.
module quadrature_decoder(
    input wire clk,
    input wire rst,
    input wire [1:0] ab,
    output reg signed [15:0] position,
    output reg invalid
);
    reg [1:0] last;
    always @(posedge clk) begin
        if (rst) begin
            last <= 0;
            position <= 0;
            invalid <= 0;
        end else begin
            last <= ab;
            invalid <= &(ab ^ last);
            case ({last,ab})
                4'h1,4'h7,4'he,4'h8: position <= position + 1'b1;
                4'h2,4'hb,4'hd,4'h4: position <= position - 1'b1;
                default: position <= position;
            endcase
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
