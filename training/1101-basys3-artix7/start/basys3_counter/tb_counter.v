`timescale 1ns/1ps
// Self-checking testbench for Basys 3 starter counter (4 LEDs).
module tb_counter;
    reg clk = 1'b0;
    always #5.000 clk = ~clk;
    wire [3:0] led;

    counter #(.DIV_BITS(2), .LEDS(4)) dut (.clk(clk), .led(led));

    integer i;
    reg [3:0] expected;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_counter);
        repeat (20) @(posedge clk); #1;
        if (^led === 1'bx) $fatal(1, "FAIL: LED outputs are unknown");
        expected = led;
        for (i = 0; i < 16; i = i + 1) begin
            repeat (4) @(posedge clk); #1;
            expected = expected + 4'd1;
            if (led !== expected) $fatal(1, "FAIL: expected %0d, got %0d", expected, led);
        end
        $display("PASS: Basys 3 starter counter showed all 16 values");
        $finish;
    end
endmodule
