// Encode one bit per two half-bit enables. A one is a low-to-high transition.
module manchester_encoder(
    input wire clk,
    input wire rst,
    input wire bit_in,
    input wire enable,
    output reg line_out,
    output reg second_half
);
    reg saved;
    always @(posedge clk) begin
        if (rst) begin
            saved <= 0;
            line_out <= 0;
            second_half <= 0;
        end else begin
            if (enable) begin
                line_out <= second_half ? saved : ~bit_in;
                if (!second_half) saved <= bit_in;
                second_half <= ~second_half;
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
