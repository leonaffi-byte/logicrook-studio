// Three synchronized 8-bit PWM channels. Output bit zero is red.
module rgb_pwm(
    input wire clk,
    input wire rst,
    input wire [7:0] red,
    input wire [7:0] green,
    input wire [7:0] blue,
    output reg [2:0] rgb
);
    reg [7:0] phase;
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            rgb <= 0;
        end else begin
            phase <= phase + 1'b1;
            rgb <= {phase < blue, phase < green, phase < red};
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
