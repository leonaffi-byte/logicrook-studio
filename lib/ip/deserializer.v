// Collect eight enabled bits MSB first. Pulse valid on the eighth bit.
module deserializer(
    input wire clk,
    input wire rst,
    input wire serial_in,
    input wire enable,
    output reg [7:0] data_out,
    output reg valid
);
    reg [2:0] index_in;
    reg [6:0] shift;
    always @(posedge clk) begin
        if (rst) begin
            index_in <= 0;
            shift <= 0;
            data_out <= 0;
            valid <= 0;
        end else begin
            valid <= enable && (&index_in);
            if (enable) begin
                shift <= {shift[5:0],serial_in};
                index_in <= index_in + 1'b1;
                if (&index_in) data_out <= {shift,serial_in};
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
