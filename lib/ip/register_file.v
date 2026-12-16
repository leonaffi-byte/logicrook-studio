// Four 16-bit registers. Synchronous read with write forwarding on collisions.
module register_file(
    input wire clk,
    input wire rst,
    input wire we,
    input wire [1:0] wa,
    input wire [15:0] wd,
    input wire [1:0] ra,
    output reg [15:0] rd
);
    reg [15:0] mem [0:3];
    integer i;
    always @(posedge clk) begin
        if (rst) begin
            rd <= 0;
            for (i=0; i<4; i=i+1) mem[i] <= 0;
        end else begin
            if (we) mem[wa] <= wd;
            rd <= we && wa == ra ? wd : mem[ra];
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
