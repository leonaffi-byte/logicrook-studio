// SPDX-License-Identifier: MPL-2.0
// Ideal 5x CLK0 for the automatic 10 ns reference-clock testbench.
// Offset edges by 100 ps to avoid races with the driver and sampler.
// The decoder and proof check the exact static profile independently.
`timescale 1ns/1ps
module CC_PLL #(parameter REF_CLK="", OUT_CLK="", PERF_MD="", LOCK_REQ=0,
    CI_FILTER_CONST=2, CP_FILTER_CONST=4)
    (input CLK_REF, CLK_FEEDBACK, USR_CLK_REF, USR_LOCKED_STDY_RST, output reg CLK0=0);
    always @(posedge CLK_REF) begin
        #0.1;
        repeat (4) begin
            CLK0=1;
            #1 CLK0=0;
            #1;
        end
        CLK0=1;
        #1 CLK0=0;
    end
endmodule
