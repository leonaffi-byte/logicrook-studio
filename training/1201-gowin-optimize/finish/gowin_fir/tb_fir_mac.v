`timescale 1ns/1ps
// Self-checking testbench for fir_core (signed impulse + runtime coeff update) and fir_mac top.
module tb_fir_mac;
    reg clk = 1'b0;
    always #18.519 clk = ~clk;

    // 1. Direct unit test of fir_core
    reg               rst    = 1'b1;
    reg               load_c = 1'b0;
    reg        [1:0]  cidx   = 2'd0;
    reg signed [15:0] cval   = 16'sd0;
    reg signed [15:0] din    = 16'sd0;
    wire signed [35:0] acc;
    wire        [15:0] dout;
    fir_core u_core (
        .clk(clk), .rst(rst),
        .load_c(load_c), .cidx(cidx), .cval(cval),
        .din(din), .acc(acc), .dout(dout)
    );

    // 2. Top-level Tang Nano 20K wrapper test
    wire [5:0] led;
    fir_mac u_top (.clk(clk), .led(led));

    integer i, toggles = 0;
    reg [5:0] prev_led;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_fir_mac);

        repeat (4) @(posedge clk);
        rst <= 1'b0;

        // Default reset coeffs: c[0]=3, c[1]=7, c[2]=5, c[3]=-2 (sum = 13).
        // Impulse din = 100 -> acc steps: 300, 1000, 1500, 1300.
        din <= 16'sd100;
        @(posedge clk);
        din <= 16'sd0;

        repeat (2) @(posedge clk); #1;
        if (acc !== 36'sd300)  $fatal(1, "FAIL: impulse tap0 expected 300, got %0d", acc);
        @(posedge clk); #1;
        if (acc !== 36'sd1000) $fatal(1, "FAIL: impulse tap1 expected 1000, got %0d", acc);
        @(posedge clk); #1;
        if (acc !== 36'sd1500) $fatal(1, "FAIL: impulse tap2 expected 1500, got %0d", acc);
        @(posedge clk); #1;
        if (acc !== 36'sd1300) $fatal(1, "FAIL: impulse tap3 expected 1300, got %0d", acc);

        // Update c[3] at runtime from -2 to +4 (new sum = 19), then send din = -10 (delta = -190).
        load_c <= 1'b1; cidx <= 2'd3; cval <= 16'sd4;
        @(posedge clk);
        load_c <= 1'b0;
        din <= -16'sd10;
        @(posedge clk);
        din <= 16'sd0;
        repeat (6) @(posedge clk); #1;
        if (acc !== 36'sd1110) $fatal(1, "FAIL: updated-coeff impulse expected 1110, got %0d", acc);

        // Verify top-level wrapper produces known, changing active-low LED outputs.
        repeat (20) @(posedge clk); #1;
        if (^led === 1'bx) $fatal(1, "FAIL: top LEDs are unknown");
        prev_led = led;
        for (i = 0; i < 64; i = i + 1) begin
            @(posedge clk); #1;
            if (^led === 1'bx) $fatal(1, "FAIL: top LEDs became unknown at cycle %0d", i);
            if (led !== prev_led) begin
                toggles = toggles + 1;
                prev_led = led;
            end
        end
        if (toggles < 4) $fatal(1, "FAIL: expected top LED activity, saw %0d changes", toggles);
        $display("PASS: fir_core impulse/coeff-update checks and fir_mac top passed (%0d LED changes)", toggles);
        $finish;
    end
endmodule
