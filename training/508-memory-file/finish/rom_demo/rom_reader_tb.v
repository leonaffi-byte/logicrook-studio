`timescale 1ns/1ps
module rom_reader_tb;
    reg         clk = 0;
    reg         rst = 1;
    wire [3:0]  addr;
    wire [15:0] data;

    rom_reader dut (.clk(clk), .rst(rst), .addr(addr), .data(data));

    always #10 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(1, rom_reader_tb);
        repeat (2) @(posedge clk);
        @(negedge clk) rst = 0;
        repeat (8) @(posedge clk);
        $finish;
    end
endmodule
