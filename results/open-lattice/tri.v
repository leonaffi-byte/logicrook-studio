module top(input clk, output pin, output sample);
    reg [5:0] state=0;
    always @(posedge clk) state<=state+1;
    assign pin=state[4]?state[5]:1'bz;
    assign sample=state[0];
endmodule
