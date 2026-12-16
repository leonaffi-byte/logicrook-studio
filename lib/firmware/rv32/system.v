// LogicRook HX8K soft processor. FPGAFLOW_TOP is replaced when creating the project.
// Target: iCE40HX8K CT256, 12 MHz. UART 115200 8N1.
module FPGAFLOW_TOP #(parameter integer CLKS_PER_BIT=104)(
    input wire clk, output wire [7:0] led, output wire uart_tx
);
    reg [3:0] por=0;
    wire resetn=&por;
    always @(posedge clk) if (!resetn) por<=por+1'b1;

    wire valid,trap;
    wire [31:0] address,write_data;
    wire [3:0] strb;
    reg ready;
    reg [31:0] read_data;
    picorv32 #(.ENABLE_COUNTERS(0),.ENABLE_COUNTERS64(0),
        .PROGADDR_RESET(0),.STACKADDR(32'h800)) core(
        .clk(clk),.resetn(resetn),.trap(trap),.mem_valid(valid),.mem_ready(ready),
        .mem_addr(address),.mem_wdata(write_data),.mem_wstrb(strb),.mem_rdata(read_data),
        .pcpi_wr(1'b0),.pcpi_rd(32'b0),.pcpi_wait(1'b0),.pcpi_ready(1'b0),.irq(32'b0)
    );
    wire [31:0] rom_data;
    boot_image program_rom(.address(address[9:2]),.data(rom_data));
    reg [31:0] ram[0:255];
    reg [7:0] gpio;
    assign led=trap ? 8'hff : gpio;

    reg [9:0] shift;
    reg [3:0] bits;
    reg [15:0] baud;
    assign uart_tx=shift[0];
    wire busy=bits!=0;
    integer lane;
    always @(posedge clk) begin
        ready<=0;
        if (!resetn) begin
            gpio<=0;
            bits<=0;
            shift<=10'h3ff;
            read_data<=0;
        end else begin
            if (busy) begin
                if (baud!=0) baud<=baud-1'b1;
                else begin
                    shift<={1'b1,shift[9:1]};
                    baud<=CLKS_PER_BIT-1;
                    bits<=bits-1'b1;
                end
            end
            if (valid && !ready) begin
                ready<=1;
                read_data<=0;
                if (address<1024) read_data<=rom_data;
                else if (address<2048) begin
                    read_data<=ram[address[9:2]];
                    for (lane=0;lane<4;lane=lane+1)
                        if (strb[lane]) ram[address[9:2]][8*lane +: 8]<=write_data[8*lane +: 8];
                end else case (address)
                    32'h10000000: begin
                        read_data<={24'd0,gpio};
                        if (strb[0]) gpio<=write_data[7:0];
                    end
                    32'h10000004: if (strb[0]) begin
                        if (busy) ready<=0;
                        else begin
                            shift<={1'b1,write_data[7:0],1'b0};
                            baud<=CLKS_PER_BIT-1;
                            bits<=10;
                        end
                    end
                    32'h10000008: read_data<={31'd0,busy};
                    default: read_data<=0;
                endcase
            end
        end
    end
endmodule
