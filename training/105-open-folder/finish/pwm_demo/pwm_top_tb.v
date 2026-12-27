`timescale 1ns/1ps
module pwm_top_tb;
    reg        clk = 0;
    reg        rst = 1;
    reg  [3:0] duty = 4'd4;
    wire       led;
    integer    i, ones;

    pwm_top dut (.clk(clk), .rst(rst), .duty(duty), .led(led));
    always #10 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, pwm_top_tb);
        repeat (2) @(posedge clk);
        rst = 0;
        ones = 0;
        for (i = 0; i < 16; i = i + 1) begin
            @(negedge clk);
            if (led) ones = ones + 1;
        end
        if (ones !== 4) $fatal(1, "FAIL expected 4 high cycles, got %0d", ones);
        $display("PASS: PWM high for %0d of 16 cycles", ones);
        $finish;
    end
endmodule
