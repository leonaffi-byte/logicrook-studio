`timescale 1ns/1ps
// Self-checking testbench for tang_counter. Prints PASS or stops with $fatal.
module tb_tang_counter;
    reg clk = 1'b0;
    always #18.519 clk = ~clk;
    wire [5:0] led;
    wire [5:0] lit = ~led;   // 1 = LED on

    tang_counter #(.DIV_BITS(2)) dut (.clk(clk), .led(led));

    integer i;
    reg [5:0] expected;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_tang_counter);
        repeat (20) @(posedge clk); #1;
        if (^lit === 1'bx) $fatal(1, "FAIL: LED outputs are unknown");
        expected = lit;
        // DIV_BITS=2 advances the visible counter once every four clocks.
        for (i = 0; i < (1 << 6); i = i + 1) begin
            repeat (4) @(posedge clk); #1;
            expected = expected + 1'b1;
            if (lit !== expected) $fatal(1, "FAIL: expected counter value %0d, got %0d", expected, lit);
        end
        $display("PASS: counter showed all %0d values", 1 << 6);
        $finish;
    end
endmodule
