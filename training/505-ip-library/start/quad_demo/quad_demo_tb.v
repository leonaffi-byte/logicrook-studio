`timescale 1ns/1ps
module quad_demo_tb;
    reg                clk = 0;
    reg                rst = 1;
    reg         [1:0]  ab  = 2'b00;
    wire signed [15:0] position;
    wire               invalid;

    quad_demo dut (
        .clk(clk), .rst(rst), .ab(ab),
        .position(position), .invalid(invalid)
    );

    always #10 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(1, quad_demo_tb);
        repeat (2) @(posedge clk);
        @(negedge clk) rst = 0;

        // Forward quadrature steps: 00 -> 01 -> 11 -> 10 -> 00 (position reaches 4)
        @(negedge clk) ab = 2'b01;
        @(negedge clk) ab = 2'b11;
        @(negedge clk) ab = 2'b10;
        @(negedge clk) ab = 2'b00;
        @(posedge clk);

        // Two-bit jump 00 -> 11 flags invalid
        @(negedge clk) ab = 2'b11;
        @(negedge clk) ab = 2'b10;
        repeat (3) @(posedge clk);
        $finish;
    end
endmodule
