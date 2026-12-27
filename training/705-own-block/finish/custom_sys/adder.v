// adder: your hardware block. The processor sees four registers of 32 bits:
//   0x0 value     read and write. Its low 8 bits drive the output
//   0x4 limit     read and write. An interrupt is requested once count reaches it. 0 is off
//   0x8 count     read. Counts clocks while it runs
//   0xC control   read and write. Bit 0 lets count run, writing bit 1 restarts it
// Names and offsets for C come from the register table on the System page. Keep both the same.
module adder(
    input wire clk,
    input wire rst,
    // The bus. Every block needs these ports, with these names and widths.
    input wire wb_cyc,
    input wire wb_stb,
    input wire wb_we,
    input wire [11:0] wb_adr,
    input wire [3:0] wb_sel,
    input wire [31:0] wb_dat_w,
    output reg [31:0] wb_dat_r,
    output reg wb_ack,
    // Optional: an interrupt request, high until its cause is gone.
    output reg irq,
    // Your own ports become pins of the FPGA, named <block>_<port>.
    output wire [7:0] out
);
    reg [31:0] value=0, limit, count;
    reg run;

    // True for one clock per access. Answer within 256 clocks, or the program stops.
    wire access=wb_cyc && wb_stb && !wb_ack;
    integer i;
    always @(posedge clk) begin
        wb_ack <= access && !rst;
        case (wb_adr[11:2])
            0: wb_dat_r <= value;
            1: wb_dat_r <= limit;
            2: wb_dat_r <= count;
            3: wb_dat_r <= {31'd0,run};
            // ADD READS HERE
            4: wb_dat_r <= value + limit;
            default: wb_dat_r <= 32'd0;
        endcase

        if (rst) begin
            value <= 0;
            limit <= 0;
            count <= 0;
            run <= 0;
            irq <= 0;
        end else begin
            // ADD YOUR LOGIC HERE
            if (run) count <= count+1'b1;
            irq <= limit!=0 && count>=limit;

            // wb_sel has one bit per byte, so that C can also write single bytes.
            if (access && wb_we) for (i=0;i<4;i=i+1) if (wb_sel[i]) case (wb_adr[11:2])
                0: value[8*i +: 8] <= wb_dat_w[8*i +: 8];
                1: limit[8*i +: 8] <= wb_dat_w[8*i +: 8];
                3: if (i==0) begin
                    run <= wb_dat_w[0];
                    if (wb_dat_w[1]) count <= 0;
                end
                // ADD WRITES HERE
                default: ;
            endcase
        end
    end
    assign out=value[7:0];
endmodule
