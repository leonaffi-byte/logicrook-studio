// explicit IO cells for iCEcube2's backend (it needs them in the netlist; Synplify inserts the same ones)
module multi_rv (input clk, input resetn, input [1:0] din, output [1:0] dout);
	wire clk_g, rst_g;
	wire [1:0] di, dq;
	SB_GB_IO #(.PIN_TYPE(6'b000001)) clk_io (.PACKAGE_PIN(clk), .GLOBAL_BUFFER_OUTPUT(clk_g));
	SB_GB_IO #(.PIN_TYPE(6'b000001)) rst_io (.PACKAGE_PIN(resetn), .GLOBAL_BUFFER_OUTPUT(rst_g));
	SB_IO #(.PIN_TYPE(6'b000001)) din0_io (.PACKAGE_PIN(din[0]), .D_IN_0(di[0]));
	SB_IO #(.PIN_TYPE(6'b000001)) din1_io (.PACKAGE_PIN(din[1]), .D_IN_0(di[1]));
	SB_IO #(.PIN_TYPE(6'b011001)) dout0_io (.PACKAGE_PIN(dout[0]), .D_OUT_0(dq[0]));
	SB_IO #(.PIN_TYPE(6'b011001)) dout1_io (.PACKAGE_PIN(dout[1]), .D_OUT_0(dq[1]));
	multi_rv_core core (.clk(clk_g), .resetn(rst_g), .din(di), .dout(dq));
endmodule
