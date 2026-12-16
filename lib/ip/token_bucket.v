// Credit limiter. Each idle refill grants one credit up to 15. A simultaneous refill can pass a request.
module token_bucket(
    input wire clk,
    input wire rst,
    input wire request,
    input wire refill,
    output reg allow,
    output reg [3:0] credits
);
    always @(posedge clk) begin
        if (rst) begin
            allow <= 0;
            credits <= 0;
        end else begin
            allow <= request && (refill || credits != 0);
            if (request && !refill && credits != 0) credits <= credits - 1'b1;
            else if (refill && !request && !(&credits)) credits <= credits + 1'b1;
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
