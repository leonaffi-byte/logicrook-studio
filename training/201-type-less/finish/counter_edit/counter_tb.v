`timescale 1ns/1ps
module counter_tb;
    reg        clk = 1'b0;
    reg        rst = 1'b1;
    reg        step_en = 1'b0;
    wire [7:0] val_out;
    wire       msb_out;
    wire       lsb_out;

    always #10 clk = ~clk;

    counter dut (
        .clk     (clk),
        .rst     (rst),
        .step_en (step_en),
        .val_out (val_out),
        .msb_out (msb_out),
        .lsb_out (lsb_out)
    );

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, counter_tb);
        repeat (2) @(posedge clk);
        rst = 1'b0;
        step_en = 1'b1;
        repeat (16) @(posedge clk);
        if (val_out !== 8'd16) $fatal(1, "FAIL expected 16, got %0d", val_out);
        $display("PASS final=%0d", val_out);
        $finish;
    end
endmodule
