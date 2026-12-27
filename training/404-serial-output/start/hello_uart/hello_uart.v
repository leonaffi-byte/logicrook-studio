// hello_uart: UART "Hello"
// Target: iCE40HX1K tq144 at 12 MHz
module hello_uart #(
    parameter integer CLKS_PER_BIT = 104,  // 12 MHz / 115200 baud
    parameter integer LEDS         = 5
) (
    input  wire       clk,
    output wire [4:0] led,
    output wire       uart_tx
);
    reg [3:0] por_cnt = 4'd0;
    wire      rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    // "Hello\r\n", one 8N1 frame per character, repeated with an idle gap.
    function [7:0] msg(input [2:0] i);
        case (i)
            3'd0: msg = "H";  3'd1: msg = "e";  3'd2: msg = "l";
            3'd3: msg = "l";  3'd4: msg = "o";  3'd5: msg = 8'h0D;
            default: msg = 8'h0A;
        endcase
    endfunction

    reg [15:0] baud = 0;
    reg [3:0]  bitn = 0;   // 0 = start, 1..8 = data, 9 = stop
    reg [2:0]  chr  = 0;
    reg [9:0]  gap  = 0;
    reg        tx   = 1'b1;
    reg        sent = 1'b0;
    wire [7:0] cur  = msg(chr);

    always @(posedge clk) begin
        if (rst) begin
            baud <= 0; bitn <= 0; chr <= 0; gap <= 0; tx <= 1'b1; sent <= 1'b0;
        end else if (baud != CLKS_PER_BIT - 1) begin
            baud <= baud + 1'b1;
        end else begin
            baud <= 0;
            if (gap != 0) begin
                gap <= gap - 1'b1;
                tx  <= 1'b1;
            end else begin
                case (bitn)
                    4'd0: tx <= 1'b0;
                    4'd1: tx <= cur[0];
                    4'd2: tx <= cur[1];
                    4'd3: tx <= cur[2];
                    4'd4: tx <= cur[3];
                    4'd5: tx <= cur[4];
                    4'd6: tx <= cur[5];
                    4'd7: tx <= cur[6];
                    4'd8: tx <= cur[7];
                    default: tx <= 1'b1;
                endcase
                if (bitn == 4'd9) begin
                    bitn <= 0;
                    if (chr == 3'd6) begin
                        chr  <= 0;
                        gap  <= 10'd40;
                        sent <= ~sent;
                    end else begin
                        chr <= chr + 1'b1;
                    end
                end else begin
                    bitn <= bitn + 1'b1;
                end
            end
        end
    end

    assign uart_tx = tx;
    assign led = {{(LEDS-1){1'b0}}, sent};
endmodule
