// Capture a 64-bit timebase atomically and read either half on a later clock.
module atomic_snapshot(
    input wire clk,
    input wire rst,
    input wire capture,
    input wire [63:0] counter,
    input wire high,
    output reg [31:0] data_out
);
    reg [63:0] snapshot;
    always @(posedge clk) begin
        if (rst) begin
            snapshot <= 0;
            data_out <= 0;
        end else begin
            if (capture) snapshot <= counter;
            data_out <= high ? snapshot[63:32] : snapshot[31:0];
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
