`timescale 1ns/1ps
// Self-checking testbench for scope_lab (starter). Checks the full 267-byte FFS1 frame.
module tb_scope_lab;
    reg clk=0;
    always #5 clk=~clk;
    wire tx;
    wire [15:0] led;
    scope_lab #(.CLKS_PER_BIT(8)) dut(.clk(clk),.led(led),.uart_tx(tx));
    integer i,k;
    reg [7:0] data,check=0;
    reg [31:0] period_ps=0;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_scope_lab);
        for (i=0;i<267;i=i+1) begin
            @(negedge tx);
            repeat(4) @(posedge clk);
            if (tx !== 0) $fatal(1,"FAIL: UART start bit");
            for (k=0;k<8;k=k+1) begin
                repeat(8) @(posedge clk);
                data[k]=tx;
            end
            repeat(8) @(posedge clk);
            if (tx !== 1) $fatal(1,"FAIL: UART stop bit");
            if (i==0 && data !== "F") $fatal(1,"FAIL: header[0] %h",data);
            if (i==1 && data !== "F") $fatal(1,"FAIL: header[1] %h",data);
            if (i==2 && data !== "S") $fatal(1,"FAIL: header[2] %h",data);
            if (i==3 && data !== "1") $fatal(1,"FAIL: header[3] %h",data);
            if (i==4 && data !== 8'd64) $fatal(1,"FAIL: PRE %d",data);
            if (i==5 && data !== 8'd0) $fatal(1,"FAIL: overrun %d",data);
            if (i>=6 && i<=9) period_ps[(i-6)*8 +: 8] = data;
            if (i==9 && period_ps !== 32'd10000) $fatal(1,"FAIL: period_ps %d",period_ps);
            if (i>=10 && i<266 && data !== ((i-10+16)&255)) $fatal(1,"FAIL: sample %d got %h",i-10,data);
            check=check^data;
        end
        if (check !== 0) $fatal(1,"FAIL: checksum mismatch");
        $display("PASS: FFS1 starter capture verified (267 bytes, PRE=64, trigger=0x50)");
        $finish;
    end
    initial #400000 $fatal(1,"FAIL: timeout waiting for FFS1 frame");
endmodule
