// Exercise the Artix-7 routed-cell model separately from synthesis and routing.
// Run with iverilog -g2012 -s ram18_tb -o ram18.vvp gui/src/engine/artix7/ram18.v tests/nextpnr/ram18_tb.v
// Then run vvp ram18.vvp.
module check_ram #(parameter integer W=18, parameter MODE="READ_FIRST")(output reg done);
    localparam N = W == 18 ? 16 : W == 9 ? 8 : W;
    localparam MASK = W == 18 ? 18'h3ffff : W == 9 ? 18'h100ff : (1 << W)-1;
    reg clk = 0, en;
    reg [13:0] addr;
    reg [1:0] we;
    reg [17:0] data;
    wire [17:0] q;
    FPGAFLOW_X7_BRAM #(
        .WIDTH(W), .WRITE_MODE(MODE), .INIT_A(18'h0005),
        .DATA({1024{16'h5ac3}}), .PARITY({1024{2'b10}})
    ) ram(.CLKARDCLK(clk), .ENARDEN(en), .ADDRARDADDR(addr),
          .DIPADIP(data[17:16]), .DIADI(data[15:0]), .WEA(we),
          .DOADO(q[15:0]), .DOPADOP(q[17:16]));

    task step(input enable, input [13:0] index, input [1:0] strobe, input [17:0] d, input [17:0] expected);
        begin
            en = enable; addr = index; we = strobe; data = d;
            #1 clk = 1; #1 clk = 0;
            if ((q & MASK) !== (expected & MASK))
                $fatal(1, "width %d mode %s addr %h got %h expected %h", W, MODE, index, q & MASK, expected & MASK);
        end
    endtask

    localparam FIRST = 18'h25ac3;
    localparam LAST = W == 18 ? FIRST : W == 9 ? 18'h1005a : 16'h5ac3 >> (16-N);
    localparam NEW = 18'h100ff;
    localparam HOLD = MODE == "NO_CHANGE";
    localparam WRITE = MODE == "WRITE_FIRST";
    initial begin
        done = 0;
        step(0, 0, 3, NEW, 5);
        step(1, 0, 0, 0, FIRST);
        step(1, 16384-N, 3, NEW, WRITE ? NEW : HOLD ? FIRST : LAST);
        step(1, 16384-N, 0, 0, NEW);
        step(0, 0, 3, NEW, NEW);
        step(1, 0, 0, 0, FIRST);
        if (W == 18) begin
            step(1, 0, 1, NEW, WRITE ? 18'h35aff : FIRST);
            step(1, 0, 0, 0, 18'h35aff);
            step(1, 0, 2, NEW, WRITE ? NEW : 18'h35aff);
            step(1, 0, 0, 0, NEW);
        end
        done = 1;
    end
endmodule

module check_ram36 #(parameter integer W=36, parameter MODE="READ_FIRST")(output reg done);
    localparam N = W >= 9 ? (W/9)*8 : W;
    localparam MASK = ((36'd1 << N)-1) | (((36'd1 << (W/9))-1) << 32);
    reg clk = 0, en;
    reg [15:0] addr;
    reg [3:0] we;
    reg [35:0] data;
    wire [35:0] q;
    FPGAFLOW_X7_BRAM #(
        .HALVES(2), .WIDTH(W), .WRITE_MODE(MODE), .INIT_A(36'h5),
        .DATA({2048{16'h5ac3}}), .PARITY({2048{2'b10}})
    ) ram(.CLKARDCLK(clk), .ENARDEN(en), .ADDRARDADDR(addr),
          .DIPADIP(data[35:32]), .DIADI(data[31:0]), .WEA(we),
          .DOADO(q[31:0]), .DOPADOP(q[35:32]));

    task step(input enable, input [14:0] index, input [3:0] strobe, input [35:0] d, input [35:0] expected);
        begin
            en = enable; addr = {1'b1, index}; we = strobe; data = d;
            #1 clk = 1; #1 clk = 0;
            if ((q & MASK) !== (expected & MASK))
                $fatal(1, "RAMB36 width %d mode %s addr %h got %h expected %h", W, MODE, index, q & MASK, expected & MASK);
        end
    endtask

    localparam FIRST = 36'ha5ac35ac3;
    localparam LAST = W >= 18 ? FIRST : W == 9 ? 36'h10000005a : 16'h5ac3 >> (16-N);
    localparam NEW = 36'h51e2d3c4b;
    localparam HOLD = MODE == "NO_CHANGE";
    localparam WRITE = MODE == "WRITE_FIRST";
    initial begin
        done = 0;
        step(0, 0, 15, NEW, 5);
        step(1, 0, 0, 0, FIRST);
        step(1, 32768-N, 15, NEW, WRITE ? NEW : HOLD ? FIRST : LAST);
        step(1, 32768-N, 0, 0, NEW);
        step(0, 0, 15, NEW, NEW);
        step(1, 0, 0, 0, FIRST);
        if (W == 36) begin
            step(1, 0, 5, NEW, WRITE ? 36'hf5a2d5a4b : FIRST);
            step(1, 0, 0, 0, 36'hf5a2d5a4b);
            step(1, 0, 10, NEW, WRITE ? NEW : 36'hf5a2d5a4b);
            step(1, 0, 0, 0, NEW);
        end
        done = 1;
    end
endmodule

module ram18_tb;
    wire [32:0] complete;
    genvar i;
    for (i=0; i<5; i=i+1) begin : widths
        localparam W = i < 3 ? (1 << i) : i == 3 ? 9 : 18;
        check_ram #(W, "READ_FIRST") r(complete[i]);
        check_ram #(W, "WRITE_FIRST") w(complete[i+5]);
        check_ram #(W, "NO_CHANGE") n(complete[i+10]);
    end
    for (i=0; i<6; i=i+1) begin : widths36
        localparam W = i < 3 ? (1 << i) : i == 3 ? 9 : i == 4 ? 18 : 36;
        check_ram36 #(W, "READ_FIRST") r(complete[i+15]);
        check_ram36 #(W, "WRITE_FIRST") w(complete[i+21]);
        check_ram36 #(W, "NO_CHANGE") n(complete[i+27]);
    end
    initial begin
        #40;
        if (complete !== {33{1'b1}}) $fatal(1, "Incomplete tests");
        $display("All 33 single-port RAMB18E1 and RAMB36E1 model checks passed");
        $finish;
    end
endmodule
