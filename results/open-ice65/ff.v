module top(input clk, input en, input rst, output led);
    reg a,b,c;
    always @(posedge clk or posedge rst)
        if (rst) a<=1; else if (en) a<=~a;
    always @(posedge clk or posedge rst)
        if (rst) b<=0; else if (en) b<=a;
    always @(posedge clk)
        if (en) c<=rst ? 1'b1 : b;
    assign led=a^b^c;
endmodule
