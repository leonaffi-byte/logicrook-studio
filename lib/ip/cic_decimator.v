// Two-stage CIC decimator by four. Unnormalized DC gain 16. Outputs valid every fourth clock.
module cic_decimator(
    input wire clk,
    input wire rst,
    input wire signed [11:0] sample,
    output reg signed [15:0] filtered,
    output reg valid
);
    reg signed [15:0] acc1, acc2, delay1, delay2;
    reg [1:0] phase;
    wire signed [15:0] next1 = acc1 + sample;
    wire signed [15:0] next2 = acc2 + next1;
    wire signed [15:0] comb1 = next2 - delay1;
    always @(posedge clk) begin
        if (rst) begin
            acc1 <= 0;
            acc2 <= 0;
            delay1 <= 0;
            delay2 <= 0;
            phase <= 0;
            filtered <= 0;
            valid <= 0;
        end else begin
            acc1 <= next1;
            acc2 <= next2;
            phase <= phase + 1'b1;
            valid <= &phase;
            if (&phase) begin
                delay1 <= next2;
                delay2 <= comb1;
                filtered <= comb1 - delay2;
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
