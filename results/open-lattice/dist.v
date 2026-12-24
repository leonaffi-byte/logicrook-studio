module top(input clk, input pin, output sample);
    reg [7:0] a=0;
    always @(posedge clk) a<=a+1; (* ram_style="distributed" *) reg [3:0] mem[0:15];
    integer i;
    initial for(i=0;i<16;i=i+1) mem[i]=i;
    always @(posedge clk) if(pin) mem[a[3:0]]<=a[7:4];
    assign sample=^mem[a[7:4]];
endmodule
