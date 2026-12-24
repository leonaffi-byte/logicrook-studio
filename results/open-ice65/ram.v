module top(input clk, input en, input rst, output led);
    wire [15:0] q;
    SB_RAM40_4K #(.INIT_0(256'h123456789abcdef00000f00d5678cafe),
                   .INIT_F(256'h80115566aa000000000000000000000000000000000000000000000000000031)) mem (
        .RDATA(q), .RCLK(clk), .RCLKE(1'b1), .RE(1'b1), .RADDR({3'b000,{8{rst}}}),
        .WCLK(clk), .WCLKE(1'b1), .WE(en), .WADDR({3'b000,{8{~rst}}}),
        .WDATA({16{rst}}), .MASK(16'b0));
    assign led = q[0] ^ q[15];
endmodule
