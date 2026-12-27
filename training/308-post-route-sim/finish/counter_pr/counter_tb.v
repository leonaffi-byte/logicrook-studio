`timescale 1ns/1ps
module counter_tb;
    reg clk = 0;
    reg rst = 1;
    wire [3:0] count;
    integer i;

    counter dut(.clk(clk), .rst(rst), .count(count));
    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, counter_tb);

        @(negedge clk);
        if (count !== 4'd0)
            $fatal(1, "FAIL reset: expected 0, got %0d", count);

        rst = 0;
        for (i = 1; i <= 16; i = i + 1) begin
            @(negedge clk);
            if (count !== i[3:0])
                $fatal(1, "FAIL step %0d: expected %0d, got %0d", i, i[3:0], count);
        end

        $display("PASS: all 17 checks passed");
        $finish;
    end
endmodule
