// SPDX-License-Identifier: ISC
// 32-bit AXI4-Lite slave with a 4 KiB aperture and one outstanding read/write.
// Connect through a protocol converter to a configured Zynq-7000 PS GP master.
module ff_pl_regs(
    input wire aclk, aresetn,
    input wire [11:0] awaddr, input wire awvalid, output wire awready,
    input wire [31:0] wdata, input wire [3:0] wstrb,
    input wire wvalid, output wire wready,
    output reg [1:0] bresp, output reg bvalid, input wire bready,
    input wire [11:0] araddr, input wire arvalid, output wire arready,
    output reg [31:0] rdata, output reg [1:0] rresp,
    output reg rvalid, input wire rready,
    output reg [7:0] leds
);
    reg got_addr,got_data;
    reg [11:0] address_q;
    reg [7:0] data_q;
    reg write_lane;
    assign awready=aresetn && !got_addr && !bvalid;
    assign wready=aresetn && !got_data && !bvalid;
    assign arready=aresetn && !rvalid;
    always @(posedge aclk) begin
        if (!aresetn) begin
            got_addr<=0;
            got_data<=0;
            bvalid<=0;
            rvalid<=0;
            leds<=0;
        end else begin
            if (awready && awvalid) begin
                got_addr<=1;
                address_q<=awaddr;
            end
            if (wready && wvalid) begin
                got_data<=1;
                data_q<=wdata[7:0];
                write_lane<=wstrb[0];
            end
            if (got_addr && got_data) begin
                if (address_q==4 && write_lane) leds<=data_q;
                bresp<=address_q==4 ? 2'b00 : 2'b10;
                bvalid<=1;
                got_data<=0;
                got_addr<=0;
            end else if (bvalid && bready) bvalid<=0;
            if (arready && arvalid) begin
                rvalid<=1;
                rresp<=0;
                case (araddr)
                    0: rdata<=32'h46465031;
                    4: rdata<={24'b0,leds};
                    default: begin rdata<=0; rresp<=2'b10; end
                endcase
            end else if (rvalid && rready) rvalid<=0;
        end
    end
endmodule
