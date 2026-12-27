`timescale 1ns/1ps
module fifo_demo_tb;
    reg         clk = 0;
    reg         rst = 1;
    reg         wr_en = 0;
    reg  [15:0] wr_data = 16'h0000;
    reg         rd_en = 0;
    wire [15:0] rd_data;
    wire        full;
    wire        empty;
    wire [4:0]  count;

    fifo_demo dut (
        .clk(clk), .rst(rst),
        .wr_en(wr_en), .wr_data(wr_data),
        .rd_en(rd_en), .rd_data(rd_data),
        .full(full), .empty(empty), .count(count)
    );

    always #10 clk = ~clk;

    initial begin : stim
        integer i;
        $dumpfile("wave.vcd");
        $dumpvars(1, fifo_demo_tb);
        repeat (2) @(posedge clk);
        rst = 0;

        // Fill all 16 slots until full goes high
        for (i = 1; i <= 17; i = i + 1) begin
            @(negedge clk);
            wr_en   = 1;
            wr_data = 16'hA000 + i[15:0];
        end
        @(negedge clk);
        wr_en = 0;
        repeat (2) @(posedge clk);

        // Drain all 16 words until empty returns high
        for (i = 1; i <= 17; i = i + 1) begin
            @(negedge clk);
            rd_en = 1;
        end
        @(negedge clk);
        rd_en = 0;
        repeat (3) @(posedge clk);
        $finish;
    end
endmodule
