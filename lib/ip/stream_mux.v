// Two-input ready/valid selector. Hold select_in stable until transfer.
module stream_mux(
    input wire [7:0] a,
    input wire av,
    input wire [7:0] b,
    input wire bv,
    input wire select_in,
    input wire ready_in,
    output wire [7:0] data_out,
    output wire valid_out,
    output wire ar,
    output wire br
);
    assign data_out = select_in ? b : a;
    assign valid_out = select_in ? bv : av;
    assign ar = ready_in && !select_in;
    assign br = ready_in && select_in;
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
