module top(input clk, output [7:0] led, output [3:0] gpio);
    reg [5:0] q = 6'b101010;
    always @(posedge clk) begin
        q <= {q[4:0], q[5] ^ q[2] ^ q[0]};
    end
    assign led[0] = q[0];
    assign led[1] = q[1];
    assign led[2] = q[2] ^ q[3];
    assign led[3] = q[0] & q[4];
    assign led[4] = q[0];
    assign led[5] = q[4] ^ q[5];
    assign led[6] = q[1] | q[5];
    assign led[7] = q[3] ^ q[4] ^ q[5];
    assign gpio[0] = ~q[0];
    assign gpio[1] = q[1];
    assign gpio[2] = q[2] ^ q[5];
    assign gpio[3] = q[3] & q[4];
endmodule
