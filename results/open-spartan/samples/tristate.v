module top(input clk, a, b, output yn, ye, ys, yw, inout pn, pe, ps, pw, output rn, re, rs, rw);
reg q;
always @(posedge clk) q <= a;
assign yn = q ? 1'bz : a;
assign pn = q ? 1'bz : a;
assign ye = b ? 1'bz : a;
assign pe = b ? 1'bz : a;
assign ys = b ? a : 1'bz;
assign ps = b ? a : 1'bz;
assign yw = (q ^ b) ? 1'bz : a;
assign pw = (q ^ b) ? 1'bz : a;
assign rn = pn;
assign re = pe;
assign rs = ps;
assign rw = pw;
endmodule
