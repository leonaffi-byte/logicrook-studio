`timescale 1ns/1ps
// Self-checking testbench for mac_fsm (pipelined finish version).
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
        begin
            #1;
            if (busy !== 1'b0 || done !== 1'b0)
                $fatal(1, "FAIL: expected idle (busy=0, done=0) before start, got busy=%b done=%b", busy, done);

            // Cycle 0: latch start -> enter S_RUN (busy goes high).
            start <= 1'b1;
            @(posedge clk); #1;
            start <= 1'b0;
            if (busy !== 1'b1 || done !== 1'b0)
                $fatal(1, "FAIL: expected busy=1 done=0 after start, got busy=%b done=%b", busy, done);

            // Cycles 1..4: feed 4 operand pairs; busy stays high through S_RUN and into S_DRAIN.
            a <= a0; b <= b0; @(posedge clk); #1;
            if (busy !== 1'b1 || done !== 1'b0) $fatal(1, "FAIL: beat 0 busy=%b done=%b", busy, done);
            a <= a1; b <= b1; @(posedge clk); #1;
            if (busy !== 1'b1 || done !== 1'b0) $fatal(1, "FAIL: beat 1 busy=%b done=%b", busy, done);
            a <= a2; b <= b2; @(posedge clk); #1;
            if (busy !== 1'b1 || done !== 1'b0) $fatal(1, "FAIL: beat 2 busy=%b done=%b", busy, done);
            a <= a3; b <= b3; @(posedge clk); #1;
            if (busy !== 1'b1 || done !== 1'b0) $fatal(1, "FAIL: beat 3 (enter S_DRAIN) busy=%b done=%b", busy, done);

            // Cycle 5 (S_DRAIN -> S_DONE): final registered product accumulates, busy drops, done still 0.
            a <= 16'sd0; b <= 16'sd0;
            @(posedge clk); #1;
            if (busy !== 1'b0 || done !== 1'b0)
                $fatal(1, "FAIL: drain cycle expected busy=0 done=0, got busy=%b done=%b", busy, done);

            // Cycle 6 (S_DONE -> S_IDLE): done pulses high for exactly one cycle with final acc.
            @(posedge clk); #1;
            if (done !== 1'b1 || busy !== 1'b0)
                $fatal(1, "FAIL: expected done=1 busy=0 on exact pipeline completion cycle, got done=%b busy=%b", done, busy);
            if (acc !== expected)
                $fatal(1, "FAIL: expected acc=%0d, got %0d", expected, acc);

            // Cycle 7: done returns low.
            @(posedge clk); #1;
            if (done !== 1'b0 || busy !== 1'b0)
                $fatal(1, "FAIL: expected done=0 busy=0 after completion pulse, got done=%b busy=%b", done, busy);
        end
    endtask

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_mac_fsm);
        repeat (4) @(posedge clk);
        rst <= 1'b0;
        @(posedge clk);

        // Burst 1: 10*2 + 20*3 + 30*4 + 40*5 = 400
        run_burst(16'sd10, 16'sd2, 16'sd20, 16'sd3, 16'sd30, 16'sd4, 16'sd40, 16'sd5, 36'sd400);

        // Burst 2 (signed): (-15)*4 + 25*(-6) + (-8)*(-9) + 100*3 = 162
        run_burst(-16'sd15, 16'sd4, 16'sd25, -16'sd6, -16'sd8, -16'sd9, 16'sd100, 16'sd3, 36'sd162);

        $display("PASS: mac_fsm pipelined verified both signed 4-beat bursts");
        $finish;
    end
endmodule
