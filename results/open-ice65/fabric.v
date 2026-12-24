module top(input clk, input en, input rst, output led);
    wire global_clk;
    SB_GB gb(.USER_SIGNAL_TO_GLOBAL_BUFFER(~clk), .GLOBAL_BUFFER_OUTPUT(global_clk));
    reg [3:0] count;
    always @(posedge global_clk)
        if (rst) count<=0;
        else if (en) count<=count+1;
    assign led=count[3];
endmodule
