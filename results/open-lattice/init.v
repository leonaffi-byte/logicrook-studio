module top(input clk, input pin, output sample);
    reg [12:0] state=0;
    reg y=0;
    always @(posedge clk) state<=state+1;
    reg mem[0:8191];
    integer i;
    initial begin
        for(i=0;i<8192;i=i+1) mem[i]=^i;
    end
    always @(posedge clk) begin
        if(state[12]) mem[state]<=pin;
        y<=mem[state+13'd256];
    end
    assign sample=y;
endmodule
