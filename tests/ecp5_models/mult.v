// mult.v (ISC): MULT18X18D with input, pipeline and output registers, for the ECP5 model tests (run.sh). Yosys never maps a multiply
// to a registered MULT18X18D, so synthesis takes a direct instance (SYNTHESIS, mult18_bus.v) and the check's RTL side the behaviour
// written out below: operands through the input registers, the product through the pipeline and output registers, each with its
// clock enable and reset, cleared at the start. What that behaviour is rests on nextpnr's and Yosys's parameter names, not on a
// chip. Macros: INA, INB, PIPE, OUT the stage's clock ("NONE" or "CLK0"..), CEA, CEB, CEP, CEO, RSA, RSB, RSP, RSO its clock enable and reset,
// RM the RESETMODE, SA, SB the operands' signedness.
`ifndef INA
`define INA "NONE"
`endif
`ifndef INB
`define INB "NONE"
`endif
`ifndef PIPE
`define PIPE "NONE"
`endif
`ifndef OUT
`define OUT "NONE"
`endif
`ifndef CEA
`define CEA "CE0"
`endif
`ifndef CEB
`define CEB "CE0"
`endif
`ifndef CEP
`define CEP "CE0"
`endif
`ifndef CEO
`define CEO "CE0"
`endif
`ifndef RSA
`define RSA "RST0"
`endif
`ifndef RSB
`define RSB "RST0"
`endif
`ifndef RSP
`define RSP "RST0"
`endif
`ifndef RSO
`define RSO "RST0"
`endif
`ifndef RM
`define RM "SYNC"
`endif
`ifndef SA
`define SA 1'b0
`endif
`ifndef SB
`define SB 1'b0
`endif
module top(input clk, input [17:0] a, b, input [7:0] c, output [35:0] p, output reg [3:0] t);
	reg [3:0] ce = 4'hf, rst = 0;
	initial t = 0;
	always @(posedge clk) begin
		t <= t + ce;	// a flip-flop to flip-flop path: nextpnr has no Fmax for a design without one
		ce <= {c[0] | c[1], c[1] | c[2], c[2] | c[3], c[3] | c[4]};
		rst <= {&c[3:0], &c[4:1], &c[5:2], &c[6:3]};
	end
`ifdef SYNTHESIS
	mult18_bus #(.REG_INPUTA_CLK(`INA), .REG_INPUTA_CE(`CEA), .REG_INPUTA_RST(`RSA), .REG_INPUTB_CLK(`INB), .REG_INPUTB_CE(`CEB), .REG_INPUTB_RST(`RSB),
		.REG_PIPELINE_CLK(`PIPE), .REG_PIPELINE_CE(`CEP), .REG_PIPELINE_RST(`RSP), .REG_OUTPUT_CLK(`OUT), .REG_OUTPUT_CE(`CEO), .REG_OUTPUT_RST(`RSO), .RESETMODE(`RM))
		m (.a(a), .b(b), .c(18'd0), .clk({4{clk}}), .ce(ce), .rst(rst), .sa(`SA), .sb(`SB), .sra(1'b0), .srb(1'b0), .sria(), .srib(), .p(p));
`else
	function integer sel(input [8*4-1:0] s);	// "CE2" or "RST2" -> 2
		sel = s[3:0];
	endfunction
	wire [17:0] ra, rb;
	stage #(18, `INA, `RM) s0 (clk, ce[sel(`CEA)], rst[sel(`RSA)], a, ra);
	stage #(18, `INB, `RM) s1 (clk, ce[sel(`CEB)], rst[sel(`RSB)], b, rb);
	wire signed [37:0] prod = $signed({`SA & ra[17], ra}) * $signed({`SB & rb[17], rb});
	wire [35:0] rp;
	stage #(36, `PIPE, `RM) s2 (clk, ce[sel(`CEP)], rst[sel(`RSP)], prod[35:0], rp);
	stage #(36, `OUT, `RM) s3 (clk, ce[sel(`CEO)], rst[sel(`RSO)], rp, p);
`endif
endmodule

`ifndef SYNTHESIS
module stage #(parameter W = 18, parameter [8*4-1:0] CLK = "NONE", parameter [8*5-1:0] RM = "SYNC") (input clk, ce, rst, input [W-1:0] d, output [W-1:0] q);
	reg [W-1:0] r = 0;
	generate
		if (CLK == "NONE") assign q = d;
		else begin
			assign q = r;
			if (RM == "ASYNC") begin
				always @(posedge clk or posedge rst) if (rst) r <= 0; else if (ce) r <= d;
			end else begin
				always @(posedge clk) if (rst) r <= 0; else if (ce) r <= d;
			end
		end
	endgenerate
endmodule
`endif
