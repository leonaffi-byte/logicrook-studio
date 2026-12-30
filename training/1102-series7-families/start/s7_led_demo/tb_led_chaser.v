`timescale 1ns/1ps
// Self-checking testbench for led_chaser. Checks one complete bounce cycle.
module tb_led_chaser;
    reg clk = 1'b0;
    always #41.667 clk = ~clk;
    wire [3:0] led;

    led_chaser #(.DIV_BITS(2)) dut (.clk(clk), .led(led));

    reg [3:0] expected [0:6];
    integer step;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_led_chaser);
        expected[0] = 4'b0001;
        expected[1] = 4'b0010;
        expected[2] = 4'b0100;
        expected[3] = 4'b1000;
        expected[4] = 4'b0100;
        expected[5] = 4'b0010;
        expected[6] = 4'b0001;

        // Wait for 16-cycle POR to finish.
        repeat (16) @(posedge clk); #1;
        if (led !== expected[0])
            $fatal(1, "FAIL: step 0 expected %b, got %b", expected[0], led);

        // DIV_BITS=2 advances pos once every 4 clock cycles.
        for (step = 1; step <= 6; step = step + 1) begin
            repeat (4) @(posedge clk); #1;
            if (led !== expected[step])
                $fatal(1, "FAIL: step %0d expected %b, got %b", step, expected[step], led);
        end
        $display("PASS: led_chaser completed full 7-step bounce sequence");
        $finish;
    end
endmodule
