`timescale 1ns/1ns
module mod10_tb;
    reg clk = 0;
    reg rst = 1;
    wire [3:0] count;
    integer step;
    reg [3:0] expected;

    mod10 dut(.clk(clk), .rst(rst), .count(count));
    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, mod10_tb);

        @(negedge clk);
        rst = 0;
        for (step = 1; step <= 12; step = step + 1) begin
            @(negedge clk);
            expected = step % 10;
            if (count !== expected)
                $fatal(1, "FAIL at %0t ns: expected %0d, got %0d", $time, expected, count);
        end

        $display("PASS: decade counter wrapped cleanly");
        $finish;
    end
endmodule
