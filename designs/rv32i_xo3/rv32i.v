`define NCORES 1
// benchmark design: a small picorv32 (RV32I, no counters, two-stage shifter) with 1 KB of block RAM, on the low-power LP8K
module core_tile (input clk, input resetn, input din, output reg dout);
	wire mem_valid, mem_instr;
	reg mem_ready;
	wire [31:0] mem_addr, mem_wdata;
	wire [3:0] mem_wstrb;
	reg [31:0] mem_rdata;
	picorv32 #(.ENABLE_COUNTERS(0), .ENABLE_COUNTERS64(0), .TWO_STAGE_SHIFT(1), .CATCH_MISALIGN(0), .CATCH_ILLINSN(0),
		.PROGADDR_RESET(32'h0), .STACKADDR(32'h400)) cpu (
		.clk(clk), .resetn(resetn), .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
		.mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata));
	reg [7:0] m0 [0:255], m1 [0:255], m2 [0:255], m3 [0:255];
	// firmware lib/fw (lib/fw/build.sh), the same for both tools
`include "fw_init_rv32i.vh"
	wire [7:0] a = mem_addr[9:2];
	always @(posedge clk) begin
		mem_ready <= 0;
		if (mem_valid && !mem_ready) begin
			mem_ready <= 1;
			if (mem_addr[31:12] == 0) begin
				mem_rdata <= {m3[a], m2[a], m1[a], m0[a]};
				if (mem_wstrb[0]) m0[a] <= mem_wdata[7:0];
				if (mem_wstrb[1]) m1[a] <= mem_wdata[15:8];
				if (mem_wstrb[2]) m2[a] <= mem_wdata[23:16];
				if (mem_wstrb[3]) m3[a] <= mem_wdata[31:24];
			end else begin
				mem_rdata <= {31'b0, din};
				if (|mem_wstrb) dout <= ^mem_wdata;
			end
		end
	end
endmodule

module multi_rv (input clk, input resetn, input [`NCORES-1:0] din, output [`NCORES-1:0] dout);
	genvar i;
	generate for (i = 0; i < `NCORES; i = i + 1) begin : g
		core_tile t (.clk(clk), .resetn(resetn), .din(din[i]), .dout(dout[i]));
	end endgenerate
endmodule
