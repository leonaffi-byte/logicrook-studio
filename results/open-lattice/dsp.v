module top(input clk, input pin, output sample);
    reg [15:0] a=0;
    reg [15:0] b=0;
    reg [31:0] q=0;
    always @(posedge clk) begin
        a<=a+pin;
        b<=b+a;
        q<=a*b;
    end
    assign sample=q[27];
endmodule
