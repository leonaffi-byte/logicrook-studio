module top(input clk, output sample);
    reg [9:0] a=0;
    always @(posedge clk) a<=a+1;
    (* ram_style="block" *) reg [31:0] mem[0:511];
    reg [31:0] q;
    integer i;
    initial for(i=0;i<512;i=i+1) mem[i]=i*19373;
    always @(posedge clk) if(a[9]) mem[a[8:0]]<={a,a,a,a};
    always @(posedge clk) q<=mem[a[8:0]];
    assign sample=^q;
endmodule
