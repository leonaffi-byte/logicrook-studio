// mac_fsm: Portable 4-beat signed 16x16 multiply-accumulate FSM (DSP-friendly pipelined).
module mac_fsm #(
    parameter integer BEATS = 4
) (
    input  wire               clk,
    input  wire               rst,
    input  wire               start,
    input  wire signed [15:0] a,
    input  wire signed [15:0] b,
    output wire               busy,
    output reg                done,
    output reg  signed [35:0] acc
);
    localparam [1:0] S_IDLE = 2'd0, S_RUN = 2'd1, S_DRAIN = 2'd2, S_DONE = 2'd3;

    reg [1:0]         state      = S_IDLE;
    reg [3:0]         cnt        = 4'd0;
    reg signed [31:0] prod_q     = 32'sd0;
    reg               prod_valid = 1'b0;

    assign busy = (state == S_RUN) || (state == S_DRAIN);

    always @(posedge clk) begin
        if (rst) begin
            state      <= S_IDLE;
            cnt        <= 4'd0;
            prod_q     <= 32'sd0;
            prod_valid <= 1'b0;
            acc        <= 36'sd0;
            done       <= 1'b0;
        end else begin
            done <= 1'b0;

            // Stage 2: accumulate the registered product from the previous cycle.
            if (prod_valid)
                acc <= acc + {{4{prod_q[31]}}, prod_q};

            case (state)
                S_IDLE: begin
                    prod_valid <= 1'b0;
                    if (start) begin
                        acc   <= 36'sd0;
                        cnt   <= 4'd0;
                        state <= S_RUN;
                    end
                end
                S_RUN: begin
                    // Stage 1: registered signed 16x16 product for clean cross-vendor DSP inference.
                    prod_q     <= a * b;
                    prod_valid <= 1'b1;
                    if (cnt == BEATS - 1) begin
                        state <= S_DRAIN;
                    end else begin
                        cnt <= cnt + 4'd1;
                    end
                end
                S_DRAIN: begin
                    prod_valid <= 1'b0;
                    state      <= S_DONE;
                end
                S_DONE: begin
                    done  <= 1'b1;
                    state <= S_IDLE;
                end
                default: state <= S_IDLE;
            endcase
        end
    end
endmodule
