module top(input clk, output [7:0] led);
    reg [55:0] q = 0;
    always @(posedge clk)
        q <= {q[54:0], ~(q[55] ^ q[53])};
    assign led = q[55:48];
endmodule
