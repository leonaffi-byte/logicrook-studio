// Hamming (7,4) with even parity in positions 1, 2 and 4.
module hamming_encode(
    input wire [3:0] data_in,
    output wire [6:0] encoded
);
    assign encoded[6:4] = data_in[3:1];
    assign encoded[3] = ^data_in[3:1];
    assign encoded[2] = data_in[0];
    assign encoded[1] = data_in[0] ^ data_in[2] ^ data_in[3];
    assign encoded[0] = data_in[0] ^ data_in[1] ^ data_in[3];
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
