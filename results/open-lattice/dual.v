module top(input clk, input pin, output sample);
    reg [9:0] a=0,b=0;
    always @(posedge clk) a<=a+1;
    always @(posedge pin) b<=b+1;
    assign sample=a[9]^b[9];
endmodule
