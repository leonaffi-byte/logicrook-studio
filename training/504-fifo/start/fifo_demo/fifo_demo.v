module fifo_demo (
    input  wire        clk,
    input  wire        rst,
    input  wire        wr_en,
    input  wire [15:0] wr_data,
    input  wire        rd_en,
    output wire [15:0] rd_data,
    output wire        full,
    output wire        empty,
    output wire [4:0]  count
);
    sync_fifo u_fifo (
        .clk     (clk),
        .rst     (rst),
        .wr_en   (wr_en),
        .wr_data (wr_data),
        .rd_en   (rd_en),
        .rd_data (rd_data),
        .full    (full),
        .empty   (empty),
        .count   (count)
    );
endmodule
