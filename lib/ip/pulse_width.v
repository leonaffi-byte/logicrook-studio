// Report the length of a completed high pulse in clocks. Saturate at 65535.
module pulse_width(
    input wire clk,
    input wire rst,
    input wire level,
    output reg [15:0] width,
    output reg valid
);
    reg [15:0] age;
    always @(posedge clk) begin
        if (rst) begin
            width <= 0;
            valid <= 0;
            age <= 0;
        end else begin
            valid <= 0;
            if (level) begin
                if (!(&age)) age <= age + 1'b1;
            end else if (age != 0) begin
                width <= age;
                valid <= 1;
                age <= 0;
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
