`timescale 1ns/1ps
// Self-checking testbench for customized scope_lab (PRE=32, trigger on pulse bit 6).
module tb_scope_lab;
    reg clk = 0;
    always #5 clk = ~clk;
    wire tx;
    wire [15:0] led;
    scope_lab #(.CLKS_PER_BIT(8)) dut(.clk(clk), .led(led), .uart_tx(tx));

    integer i, k;
    reg [7:0] data, check = 0;
    reg [7:0] samples [0:255];
    reg [31:0] period_ps = 0;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_scope_lab);
        for (i = 0; i < 267; i = i + 1) begin
            @(negedge tx);
            repeat (4) @(posedge clk);
            if (tx !== 0) $fatal(1, "FAIL: UART start bit");
            for (k = 0; k < 8; k = k + 1) begin
                repeat (8) @(posedge clk);
                data[k] = tx;
            end
            repeat (8) @(posedge clk);
            if (tx !== 1) $fatal(1, "FAIL: UART stop bit");
            if (i == 0 && data !== "F") $fatal(1, "FAIL: header[0] %h", data);
            if (i == 1 && data !== "F") $fatal(1, "FAIL: header[1] %h", data);
            if (i == 2 && data !== "S") $fatal(1, "FAIL: header[2] %h", data);
            if (i == 3 && data !== "1") $fatal(1, "FAIL: header[3] %h", data);
            if (i == 4 && data !== 8'd32) $fatal(1, "FAIL: PRE %d, expected 32", data);
            if (i == 5 && data !== 8'd0) $fatal(1, "FAIL: overrun %d", data);
            if (i >= 6 && i <= 9) period_ps[(i - 6) * 8 +: 8] = data;
            if (i == 9 && period_ps !== 32'd10000) $fatal(1, "FAIL: period_ps %d", period_ps);
            if (i >= 10 && i < 266) samples[i - 10] = data;
            check = check ^ data;
        end
        if (check !== 0) $fatal(1, "FAIL: checksum mismatch");
        if (samples[31][6] !== 1'b0) $fatal(1, "FAIL: expected pulse=0 before trigger, got %b", samples[31]);
        if (samples[32][6] !== 1'b1) $fatal(1, "FAIL: expected pulse=1 at trigger sample 32, got %b", samples[32]);
        if (samples[32][3:0] !== 4'hA) $fatal(1, "FAIL: expected count=0xA at trigger, got 0x%h", samples[32][3:0]);
        if (samples[32][7] !== 1'b1) $fatal(1, "FAIL: expected busy_flag=1 at trigger, got %b", samples[32][7]);
        $display("PASS: FFS1 custom capture verified (PRE=32, trigger pulse=1 at count=0xA)");
        $finish;
    end
    initial #400000 $fatal(1, "FAIL: timeout waiting for FFS1 frame");
endmodule
