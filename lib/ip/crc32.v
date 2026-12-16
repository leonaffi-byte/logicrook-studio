// CRC-32/ISO-HDLC byte update. Seed 0xffffffff. Final XOR 0xffffffff.
module crc32(
    input wire [31:0] crc_in,
    input wire [7:0] data_in,
    output wire [31:0] crc_out
);
    reg [31:0] state;
    integer i;
    always @* begin
        state = crc_in ^ data_in;
        for (i=0; i<8; i=i+1)
            state = (state >> 1) ^ (state[0] ? 32'hedb88320 : 32'd0);
    end
    assign crc_out = state;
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
