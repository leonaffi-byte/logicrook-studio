// Compile with ram18.v. The reference values are literal data and parity bytes.
// Exercise each supported port arrangement, including same-address collisions.
module ram_dual_tb;
    reg clk = 0, ena = 1, enb = 1;
    reg [13:0] a = 0, b = 0;
    reg [3:0] web = 0;
    reg we = 0;
    reg [15:0] da = 16'h42a1, db = 16'h75b3;
    wire [15:0] ta, tb, wa, wb, rb;
    wire [1:0] tpa, tpb, wpa, wpb, rpb;
    wire [31:0] la, lb;
    wire [3:0] lpa, lpb;
    FPGAFLOW_X7_BRAM_DUAL #(.DATA(16'h6789), .PARITY(2'b10)) both (
        clk,clk,ena,enb,a,b,da,db,2'b01,2'b11,2'b00,web,ta,tb,tpa,tpb);
    FPGAFLOW_X7_BRAM_DUAL #(.WIDE(1), .WIDTH(36), .DATA(32'h12345678),
            .PARITY(4'b1010), .INIT_A(18'h13579), .INIT_B(18'h2ace0)) wide (
        clk,clk,ena,enb,a,b,da,db,2'b01,2'b11,2'b00,web,wa,wb,wpa,wpb);
    FPGAFLOW_X7_BRAM_DUAL #(.WIDTH(9), .WRITE_A(1), .DATA(16'h4567)) narrow (
        clk,clk,ena,enb,a,b,da,db,2'b01,2'b11,{2{we}},4'b0,,rb,,rpb);
    FPGAFLOW_X7_BRAM_DUAL #(.WIDTH(36), .HALVES(2), .DATA(32'h12345678)) large_ram (
        clk,clk,ena,enb,{2'b10,a},{2'b10,b},32'h0,{db,da},4'h0,4'hd,4'h0,{4'h0,web},la,lb,lpa,lpb);

    task tick;
        begin #2 clk=1; #2 clk=0; end
    endtask
    initial begin
        #1;
        if ({wpa,wa,wpb,wb} !== {18'h13579,18'h2ace0}) $fatal(1,"initial outputs");
        web=15; we=1;
        tick;
        if ({tpa,ta,tpb,tb} !== {2'b10,16'h6789,2'b10,16'h6789}) $fatal(1,"TDP read first");
        if ({wpb,wpa,wb,wa} !== 36'ha12345678) $fatal(1,"wide read first");
        if ({rpb[0],rb[7:0]} !== 9'h067 || {la,lb} !== {2{32'h12345678}}) $fatal(1,"read first");
        web=0; we=0;
        tick;
        if ({tpa,ta,tpb,tb} !== {2{18'h375b3}}) $fatal(1,"TDP write");
        if ({rpb[0],rb[7:0]} !== 9'h1a1 || {rpb[1],rb[15:8]} !== 9'bx) $fatal(1,"narrow");
        if ({wpb,wpa,wb,wa} !== 36'hd75b342a1) $fatal(1,"wide write");
        if ({lpa,la,lpb,lb} !== {2{36'hd75b342a1}}) $fatal(1,"large write");
        ena=0; da=16'h9748; db=16'h5a11; web=4'b0101;
        tick;
        if ({wpb,wpa,wb,wa} !== 36'hd75b342a1) $fatal(1,"wide disabled");
        ena=1; web=0;
        tick;
        if ({wpb,wpa,wb,wa} !== 36'hd75114248) $fatal(1,"wide byte enable");
        b=32; web=15; db=16'hcafe; da=16'h3141;
        tick;
        web=0; a=32; b=0;
        tick;
        if (ta!==16'hcafe || {wb,wa}!==32'hcafe3141 || la!==32'hcafe3141)
            $fatal(1,"independent addresses");
        enb=0; db=0; web=15; b=32;
        tick;
        enb=1; web=0;
        tick;
        if (tb!==16'hcafe || {wb,wa}!==32'hcafe3141 || lb!==32'hcafe3141)
            $fatal(1,"disabled write");
        $display("PASS dual-port 7-series RAM");
        $finish;
    end
endmodule
