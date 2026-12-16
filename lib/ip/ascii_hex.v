// Decode one ASCII hex digit. Flag invalid characters.
module ascii_hex(
    input wire [7:0] ascii,
    output wire [3:0] nibble,
    output wire valid
);
    wire digit = ascii >= 48 && ascii <= 57;
    wire [7:0] lower = ascii | 8'h20;
    wire letter = lower >= 97 && lower <= 102;
    assign valid = digit || letter;
    assign nibble = digit ? ascii - 48 : letter ? lower - 87 : 0;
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
