module top(input clk, input pin, output sample);
  reg [9:0] addr = 0;
  reg [17:0] a[0:1023], b[0:1023];
  integer i;
  initial for (i=0;i<1024;i=i+1) begin
    a[i]=i*127;
    b[i]=i*137;
  end
  reg [17:0] q0, q1;
  always @(posedge clk) begin
    addr<=addr+1;
    if (pin) a[addr]<=q1;
    if (!pin) b[addr]<=q0;
    q0<=a[addr+10'd123];
    q1<=b[addr+10'd654];
  end
  assign sample=^(q0+q1);
endmodule
