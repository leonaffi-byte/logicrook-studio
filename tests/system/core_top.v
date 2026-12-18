// The system core with two hand-written blocks, for tests that must not depend on the generator.
module core_top #(
    parameter integer CLKS_PER_BIT=8,
    parameter integer MEMORY_KB=8,
    parameter PROGRAM="echo.hex"
)(
    input wire clk,
    input wire uart_rx,
    output wire uart_tx,
    output wire [7:0] led
);
    reg [9:0] started=0;
    wire rst=~&started;
    always @(posedge clk) if (rst) started <= started+1'b1;

    wire stop, mem_write, exited, trapped, faulted;
    wire [15:2] mem_addr;
    wire [31:0] mem_wdata, mem_rdata, cpu_addr;
    wire [7:0] exit_code, text_out, text_in;
    wire text_out_valid, text_out_ready, text_in_valid;
    wire wb_rst, wb_cyc, wb_we;
    wire [15:1] wb_stb;
    wire [11:0] wb_adr;
    wire [3:0] wb_sel;
    wire [31:0] wb_dat_w;

    wire hold=1'b0;
    wire busy;
    ff_system_link #(.CLKS_PER_BIT(CLKS_PER_BIT),.MEMORY_KB(MEMORY_KB),.CLOCK_HZ(32'd12000000)) ff_link(
        .interface_hash(64'h8877665544332211),.source_hash(64'h1122334455667788),
        .clk(clk),.rst(rst),.rx(uart_rx),.hold(hold),.tx(uart_tx),.busy(busy),
        .stop(stop),.mem_write(mem_write),.mem_addr(mem_addr),.mem_wdata(mem_wdata),.mem_rdata(mem_rdata),
        .exited(exited),.trapped(trapped),.faulted(faulted),.exit_code(exit_code),.cpu_addr(cpu_addr),
        .text_out(text_out),.text_out_valid(text_out_valid),.text_out_ready(text_out_ready),
        .text_in(text_in),.text_in_valid(text_in_valid));

    // Slot 1: 0 scratch, 4 interrupt request, 8 never answers, C answers after 200 clocks.
    reg [31:0] scratch, slow;
    reg request, ack;
    reg [7:0] delay;
    wire select=wb_stb[1] && !ack;
    wire [1:0] register=wb_adr[3:2];
    integer i;
    always @(posedge clk) begin
        ack <= 0;
        delay <= select && register==3 ? delay+1'b1 : 8'd0;
        if (wb_rst) begin
            scratch <= 0;
            request <= 0;
        end else if (select && (register[1]==0 || delay==200)) begin
            ack <= 1;
            if (wb_we) case (register)
                0: for (i=0;i<4;i=i+1) if (wb_sel[i]) scratch[8*i +: 8] <= wb_dat_w[8*i +: 8];
                1: request <= wb_dat_w[0];
                default: slow <= wb_dat_w;
            endcase
        end
    end
    wire [31:0] data=register==0 ? scratch : register==1 ? {31'd0,request} : slow;

    // Slot 2: eight PWM levels, about the size of a user's first block.
    reg [7:0] level [0:7];
    reg [7:0] phase=0, on=0;
    reg pwm_ack=0;
    integer c;
    always @(posedge clk) begin
        phase <= phase+1'b1;
        pwm_ack <= wb_stb[2] && !pwm_ack;
        for (c=0;c<8;c=c+1) begin
            on[c] <= phase<level[c];
            if (wb_rst) level[c] <= 8*c;
            else if (wb_stb[2] && wb_we && wb_adr[4:2]==c) level[c] <= wb_dat_w[7:0];
        end
    end
    assign led=on;

    ff_system_core #(.MEMORY_KB(MEMORY_KB),.CLOCK_HZ(32'd12000000),.PROGRAM(PROGRAM)) core(
        .clk(clk),.rst(rst),.stop(stop),
        .mem_write(mem_write),.mem_addr(mem_addr),.mem_wdata(mem_wdata),.mem_rdata(mem_rdata),
        .exited(exited),.trapped(trapped),.faulted(faulted),.exit_code(exit_code),.cpu_addr(cpu_addr),
        .text_out(text_out),.text_out_valid(text_out_valid),.text_out_ready(text_out_ready),
        .text_in(text_in),.text_in_valid(text_in_valid),
        .wb_rst(wb_rst),.wb_cyc(wb_cyc),.wb_stb(wb_stb),.wb_we(wb_we),.wb_adr(wb_adr),.wb_sel(wb_sel),
        .wb_dat_w(wb_dat_w),.wb_dat_r({416'd0,24'd0,level[wb_adr[4:2]],data}),.wb_ack({13'd0,pwm_ack,ack}),.irq({14'd0,request}));
endmodule
