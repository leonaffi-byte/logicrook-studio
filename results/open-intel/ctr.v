module ctr(input clk, input rstn, input en, input [2:0] sel, output reg [7:0] n, output y, output z);
  always @(posedge clk or negedge rstn) if (!rstn) n <= 0; else if (en) n <= n + 1;
  assign y = n[sel]; assign z = n[7:4] > {1'b0, sel};
endmodule
