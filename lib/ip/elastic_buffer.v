// One-entry ready/valid register. Output data remains stable during a stall.
module elastic_buffer(
    input wire clk,
    input wire rst,
    input wire [7:0] data_in,
    input wire in_valid,
    input wire out_ready,
    output wire in_ready,
    output reg [7:0] data_out,
    output reg out_valid
);
    assign in_ready = !out_valid || out_ready;
    always @(posedge clk) begin
        if (rst) begin
            data_out <= 0;
            out_valid <= 0;
        end else begin
            if (in_ready) begin
                out_valid <= in_valid;
                if (in_valid) data_out <= data_in;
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
