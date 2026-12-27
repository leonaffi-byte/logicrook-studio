`timescale 1ns/1ps
// Self-checking testbench for demo. Prints PASS or stops with $fatal.
module tb_demo;
    reg clk = 1'b0;
    always #41.667 clk = ~clk;
    wire [4:0] led;
    wire [4:0] lit = led;   // 1 = LED on

    demo #(.DIV_BITS(2)) dut (.clk(clk), .led(led));

    integer i;
    reg [4:0] expected;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_demo);
        repeat (20) @(posedge clk); #1;
        if (^lit === 1'bx) $fatal(1, "FAIL: LED outputs are unknown");
        expected = lit;
        // DIV_BITS=2 advances the visible counter once every four clocks.
        for (i = 0; i < (1 << 5); i = i + 1) begin
            repeat (4) @(posedge clk); #1;
            expected = expected + 1'b1;
            if (lit !== expected) $fatal(1, "FAIL: expected counter value %0d, got %0d", expected, lit);
        end
        $display("PASS: counter showed all %0d values", 1 << 5);
        $finish;
    end
endmodule
