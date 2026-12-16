// Arm a single-shot probe. The first matching sample freezes until rearmed.
module trigger_capture(
    input wire clk,
    input wire rst,
    input wire arm,
    input wire [15:0] sample,
    input wire [15:0] pattern,
    input wire [15:0] mask,
    output reg [15:0] captured,
    output reg valid
);
    reg armed;
    always @(posedge clk) begin
        if (rst) begin
            armed <= 0;
            valid <= 0;
            captured <= 0;
        end else begin
            if (arm) begin
                armed <= 1;
                valid <= 0;
            end else if (armed && (((sample ^ pattern) & mask) == 0)) begin
                captured <= sample;
                valid <= 1;
                armed <= 0;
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
