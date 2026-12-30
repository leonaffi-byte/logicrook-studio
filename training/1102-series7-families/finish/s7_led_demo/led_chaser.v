// led_chaser: Portable 4-LED back-and-forth chaser for Xilinx 7-series boards.
module led_chaser #(
    parameter integer DIV_BITS = 20
) (
    input  wire       clk,
    output wire [3:0] led
);
    // Power-on reset held for 16 clock cycles after configuration.
    reg [3:0] por_cnt = 4'd0;
    wire      rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    reg [DIV_BITS-1:0] div_cnt = {DIV_BITS{1'b0}};
    reg [3:0]          pos     = 4'b0001;
    reg                dir_up  = 1'b1;

    always @(posedge clk) begin
        if (rst) begin
            div_cnt <= {DIV_BITS{1'b0}};
            pos     <= 4'b0001;
            dir_up  <= 1'b1;
        end else begin
            div_cnt <= div_cnt + 1'b1;
            if (&div_cnt) begin
                if (dir_up) begin
                    if (pos == 4'b1000) begin
                        pos    <= 4'b0100;
                        dir_up <= 1'b0;
                    end else begin
                        pos <= {pos[2:0], 1'b0};
                    end
                end else begin
                    if (pos == 4'b0001) begin
                        pos    <= 4'b0010;
                        dir_up <= 1'b1;
                    end else begin
                        pos <= {1'b0, pos[3:1]};
                    end
                end
            end
        end
    end

    assign led = pos;
endmodule
