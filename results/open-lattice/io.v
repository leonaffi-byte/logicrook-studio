module top(input clk, inout pin, output sample);
    reg [5:0] state=0;
    always @(posedge clk) state<=state+1;
    assign pin=state[4]?state[5]:1'bz;
    assign sample=pin;
endmodule
