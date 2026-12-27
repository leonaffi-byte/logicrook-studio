`timescale 1ns/1ps
module wave_gen_tb;
    reg clk = 0;
    reg rst = 1;
    wire pulse;
    wire signed [7:0] sine;
    wire [7:0] ramp;
    wire [7:0] tag;
    wire [7:0] phase_dbg;

    wave_gen dut(
        .clk(clk), .rst(rst), .pulse(pulse),
        .sine(sine), .ramp(ramp), .tag(tag), .phase_dbg(phase_dbg)
    );

    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(1, wave_gen_tb);
        #20 rst = 0;
        #4020 $finish;
    end
endmodule
