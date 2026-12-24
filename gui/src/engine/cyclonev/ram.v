// SPDX-License-Identifier: MPL-2.0
// Yosys intel_alm/common/bram_m10k_map.v selects active-high WREN only
// for 256x40. The bundled mem_sim.v uses a nonconstant part select and
// unconditional inversion. Model a synchronous old-data read explicitly.
module MISTRAL_M10K #(parameter CFG_ABITS=10, CFG_DBITS=10,
    parameter [(CFG_DBITS << CFG_ABITS)-1:0] INIT=0)
    (input CLK1, A1EN, B1EN,
     input [CFG_ABITS-1:0] A1ADDR, B1ADDR,
     input [CFG_DBITS-1:0] A1DATA, output reg [CFG_DBITS-1:0] B1DATA);
    reg [CFG_DBITS-1:0] mem [0:(1<<CFG_ABITS)-1];
    integer i;
    initial for (i=0; i<(1<<CFG_ABITS); i=i+1)
        mem[i] = INIT[i*CFG_DBITS +: CFG_DBITS];
    always @(posedge CLK1) begin
        if (CFG_DBITS == 40 ? A1EN : !A1EN) mem[A1ADDR] <= A1DATA;
        if (B1EN) B1DATA <= mem[B1ADDR];
    end
endmodule

module MISTRAL_MLAB(input CLK1, A1EN, A1DATA, input [4:0] A1ADDR, B1ADDR, output B1DATA);
    reg [31:0] mem = 0;
    always @(posedge CLK1) if (A1EN) mem[A1ADDR] <= A1DATA;
    assign B1DATA = mem[B1ADDR];
endmodule
