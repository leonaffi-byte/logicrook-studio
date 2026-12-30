`timescale 1ns/1ps
// Self-checking testbench for cv_pwm (DE1-SoC finished, 10 LEDs).
module tb_cv_pwm;
    reg clk = 1'b0;
    always #10.000 clk = ~clk;
    wire [9:0] led;

    cv_pwm #(.STEP_BITS(2), .LEDS(10)) dut (.clk(clk), .led(led));

    integer i, on_early = 0, on_late = 0;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_cv_pwm);
        repeat (20) @(posedge clk);
        for (i = 0; i < 1024; i = i + 1) begin
            @(posedge clk); #1;
            if (^led === 1'bx) $fatal(1, "FAIL: LED outputs are unknown at cycle %0d", i);
            if (led !== {10{led[0]}}) $fatal(1, "FAIL: LED bits diverged: %b", led);
            if (led[0] === 1'b1 && i < 256)              on_early = on_early + 1;
            if (led[0] === 1'b1 && i >= 768 && i < 1024) on_late  = on_late + 1;
        end
        if (on_late <= on_early)
            $fatal(1, "FAIL: brightness did not increase (%0d then %0d)", on_early, on_late);
        $display("PASS: DE1-SoC PWM duty rose from %0d to %0d of 256 cycles", on_early, on_late);
        $finish;
    end
endmodule
