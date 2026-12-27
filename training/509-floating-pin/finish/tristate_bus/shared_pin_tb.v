`timescale 1ns/1ps
module shared_pin_tb;
    reg  clk = 0;
    reg  rst = 1;
    reg  enable = 0;
    reg  value = 0;
    wire bus;

    shared_pin dut (
        .clk(clk), .rst(rst),
        .enable(enable), .value(value),
        .bus(bus)
    );

    always #10 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(1, shared_pin_tb);
        repeat (2) @(posedge clk);
        @(negedge clk) rst = 0;

        // Release bus (high-Z) for 2 cycles
        repeat (2) @(posedge clk);

        // Drive 1, then 0 onto the shared line
        @(negedge clk) begin enable = 1; value = 1; end
        repeat (2) @(posedge clk);
        @(negedge clk) begin enable = 1; value = 0; end
        repeat (2) @(posedge clk);

        // Release bus back to high-Z
        @(negedge clk) begin enable = 0; value = 1; end
        repeat (3) @(posedge clk);
        $finish;
    end
endmodule
