module top(output sample);
    wire clk;
    OSCA #(.HF_CLK_DIV("8")) osc (.HFOUTEN(1'b1),.HFSDSCEN(1'b0),.HFCLKOUT(clk));
    reg [9:0] a=0;
    always @(posedge clk) a<=a+1;
    assign sample=a[9];
endmodule
