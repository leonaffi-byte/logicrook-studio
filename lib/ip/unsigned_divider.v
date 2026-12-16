// Restoring division in eight clocks. Start only when idle. Zero divisor raises error and done.
module unsigned_divider(
    input wire clk,
    input wire rst,
    input wire start,
    input wire [7:0] numerator,
    input wire [7:0] denominator,
    output reg [7:0] quotient,
    output reg [7:0] remainder,
    output reg busy,
    output reg done,
    output reg error
);
    reg [7:0] divisor;
    reg [2:0] rounds;
    wire [8:0] candidate = {remainder, quotient[7]};
    wire take = candidate >= divisor;
    always @(posedge clk) begin
        if (rst) begin
            quotient <= 0;
            remainder <= 0;
            busy <= 0;
            done <= 0;
            error <= 0;
            divisor <= 0;
            rounds <= 0;
        end else begin
            done <= 0;
            if (!busy && start) begin
                error <= denominator == 0;
                busy <= denominator != 0;
                done <= denominator == 0;
                divisor <= denominator;
                quotient <= numerator;
                remainder <= 0;
                rounds <= 7;
            end else if (busy) begin
                quotient <= {quotient[6:0], take};
                remainder <= take ? candidate - divisor : candidate;
                rounds <= rounds - 1'b1;
                if (!rounds) begin
                    busy <= 0;
                    done <= 1;
                end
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
