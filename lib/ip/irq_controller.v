// Eight sticky interrupt causes with masking. New events win over clear. IRQ updates on the same edge as pending.
module irq_controller(
    input wire clk,
    input wire rst,
    input wire [7:0] events,
    input wire [7:0] mask,
    input wire [7:0] clear,
    output reg [7:0] pending,
    output reg irq
);
    wire [7:0] next_pending = (pending & ~clear) | events;
    always @(posedge clk) begin
        if (rst) begin
            pending <= 0;
            irq <= 0;
        end else begin
            pending <= next_pending;
            irq <= |(next_pending & mask);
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
