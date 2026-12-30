`timescale 1ns/1ps
// Self-checking testbench for mac_fsm (unpipelined starter).
module tb_mac_fsm;
    reg clk = 1'b0;
    always #20.833 clk = ~clk;

    reg                rst   = 1'b1;
    reg                start = 1'b0;
    reg  signed [15:0] a     = 16'sd0;
    reg  signed [15:0] b     = 16'sd0;
    wire               busy;
    wire               done;
    wire signed [35:0] acc;

    mac_fsm #(.BEATS(4)) dut (
        .clk(clk), .rst(rst), .start(start),
        .a(a), .b(b), .busy(busy), .done(done), .acc(acc)
    );

    task run_burst(
        input signed [15:0] a0, input signed [15:0] b0,
        input signed [15:0] a1, input signed [15:0] b1,
        input signed [15:0] a2, input signed [15:0] b2,
        input signed [15:0] a3, input signed [15:0] b3,
        input signed [35:0] expected
    );
        integer guard;
        begin
            start <= 1'b1;
            @(posedge clk);
            start <= 1'b0;
            a <= a0; b <= b0; @(posedge clk);
            a <= a1; b <= b1; @(posedge clk);
            a <= a2; b <= b2; @(posedge clk);
            a <= a3; b <= b3; @(posedge clk);
            a <= 16'sd0; b <= 16'sd0;
            guard = 0;
            while (!done && guard < 16) begin
                @(posedge clk); #1;
                guard = guard + 1;
            end
            if (!done) $fatal(1, "FAIL: timed out waiting for done");
            if (acc !== expected)
                $fatal(1, "FAIL: expected acc=%0d, got %0d", expected, acc);
        end
    endtask

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_mac_fsm);
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        @(posedge clk);

        // Burst 1: 10*2 + 20*3 + 30*4 + 40*5 = 20 + 60 + 120 + 200 = 400
        run_burst(16'sd10, 16'sd2, 16'sd20, 16'sd3, 16'sd30, 16'sd4, 16'sd40, 16'sd5, 36'sd400);

        // Burst 2 (signed): (-15)*4 + 25*(-6) + (-8)*(-9) + 100*3 = -60 - 150 + 72 + 300 = 162
        run_burst(-16'sd15, 16'sd4, 16'sd25, -16'sd6, -16'sd8, -16'sd9, 16'sd100, 16'sd3, 36'sd162);

        $display("PASS: mac_fsm starter verified both signed 4-beat bursts");
        $finish;
    end
endmodule
