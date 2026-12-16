// Emit low byte then high byte on successive clocks. Load only when busy is low.
module byte_unpacker(
    input wire clk,
    input wire rst,
    input wire [15:0] word_in,
    input wire load,
    output reg [7:0] byte_out,
    output reg valid,
    output reg busy
);
    reg [7:0] upper;
    always @(posedge clk) begin
        if (rst) begin
            valid <= 0;
            busy <= 0;
            upper <= 0;
            byte_out <= 0;
        end else begin
            valid <= load || busy;
            busy <= 0;
            if (busy) byte_out <= upper;
            else if (load) begin
                byte_out <= word_in[7:0];
                upper <= word_in[15:8];
                busy <= 1;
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
