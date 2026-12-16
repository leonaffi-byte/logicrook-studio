// Count accepted bytes including the final transfer. Wrap at 65536.
module packet_length(
    input wire clk,
    input wire rst,
    input wire valid,
    input wire ready,
    input wire last,
    output reg [15:0] length,
    output reg done
);
    reg [15:0] count;
    always @(posedge clk) begin
        if (rst) begin
            length <= 0;
            done <= 0;
            count <= 0;
        end else begin
            done <= valid && ready && last;
            if (valid && ready) begin
                if (last) begin
                    length <= count + 1'b1;
                    count <= 0;
                end else count <= count + 1'b1;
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
