// Correct one error in Hamming (7,4). Multiple errors can be miscorrected.
module hamming_decode(
    input wire [6:0] encoded,
    output wire [3:0] data_out,
    output wire [2:0] syndrome
);
    wire [6:0] fixed = encoded ^ (7'b1 << (syndrome - 1'b1));
    assign syndrome[0] = ^(encoded & 7'b1010101);
    assign syndrome[1] = ^(encoded & 7'b1100110);
    assign syndrome[2] = ^(encoded & 7'b1111000);
    assign data_out = {fixed[6:4],fixed[2]};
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
