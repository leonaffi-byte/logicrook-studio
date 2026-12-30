// LogicRook single-clock logic analyzer. Connect only synchronous probes.
// Capture 256 8-bit samples. Arm with a one-cycle pulse while idle.
// Parameters: 0 <= PRE <= 255, 2 <= CLKS_PER_BIT <= 65535.
module ff_scope #(
    parameter integer PRE=64,
    parameter integer PERIOD_PS=83333,
    parameter integer CLKS_PER_BIT=104
)(
    input wire clk, rst, arm,
    input wire [7:0] probes, trigger_mask, trigger_value,
    output wire uart_tx, busy,
    output reg overrun
);
    localparam IDLE=0, CAPTURE=1, SEND=2;
    reg [1:0] state;
    reg [7:0] samples[0:255];
    reg [7:0] wr, rd, history, post_left;
    reg [7:0] sample_q;
    reg fired;
    wire hit = !fired && history >= PRE &&
               ((probes ^ trigger_value) & trigger_mask) == 0;
    assign busy = state != IDLE;

    // Synchronous read and write allow inference of block RAM.
    wire [7:0] addr = (state==CAPTURE) ? wr : rd;
    always @(posedge clk) begin
        if (state==CAPTURE) samples[addr] <= probes;
        else sample_q <= samples[addr];
    end

    reg [8:0] pos;
    reg [7:0] check;
    reg [9:0] shift;
    reg [3:0] left;
    reg [15:0] timer;
    reg [7:0] data;
    assign uart_tx = shift[0];
    always @* begin
        case (pos)
            0: data = "F";
            1: data = "F";
            2: data = "S";
            3: data = "1";
            4: data = PRE;
            5: data = {7'b0,overrun};
            6: data = PERIOD_PS[7:0];
            7: data = PERIOD_PS[15:8];
            8: data = PERIOD_PS[23:16];
            9: data = PERIOD_PS[31:24];
            266: data = check;
            default: data = sample_q;
        endcase
    end
    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            shift <= 10'h3ff;
            overrun <= 0;
            wr <= 0;
            rd <= 0;
        end else begin
            if (busy && arm) overrun <= 1;
            case (state)
                IDLE: if (arm) begin
                    state <= CAPTURE;
                    history <= 0;
                    fired <= 0;
                    overrun <= 0;
                    wr <= 0;
                end
                CAPTURE: begin
                    wr <= wr + 1'b1;
                    if (history != 255) history <= history + 1'b1;
                    if (hit) begin
                        fired <= 1;
                        post_left <= 255-PRE;
                    end else if (fired) post_left <= post_left - 1'b1;
                    if ((hit && PRE==255) || (fired && post_left==1)) begin
                        state <= SEND;
                        rd <= wr + 1'b1;
                        pos <= 0;
                        check <= 0;
                        left <= 0;
                    end
                end
                SEND: begin
                    if (left==0) begin
                        if (pos==267) state <= IDLE;
                        else begin
                            shift <= {1'b1,data,1'b0};
                            timer <= CLKS_PER_BIT-1;
                            left <= 10;
                            check <= check ^ data;
                            if (pos>=10 && pos<266) rd <= rd + 1'b1;
                            pos <= pos + 1'b1;
                        end
                    end else if (timer!=0) timer <= timer - 1'b1;
                    else begin
                        shift <= {1'b1,shift[9:1]};
                        left <= left - 1'b1;
                        timer <= CLKS_PER_BIT-1;
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
