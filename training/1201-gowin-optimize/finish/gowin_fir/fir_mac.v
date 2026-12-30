// fir_mac: 4-tap runtime-coefficient signed 16-bit FIR filter + carry accumulator.
// Target: Sipeed Tang Nano 20K (GW2AR-18C, QFN88) at 27 MHz. LEDs are active-low.
module fir_core (
    input  wire               clk,
    input  wire               rst,
    input  wire               load_c,
    input  wire        [1:0]  cidx,
    input  wire signed [15:0] cval,
    input  wire signed [15:0] din,
    output reg  signed [35:0] acc,
    output wire        [15:0] dout
);
    reg signed [15:0] c [0:3];
    reg signed [15:0] x0 = 16'sd0, x1 = 16'sd0, x2 = 16'sd0, x3 = 16'sd0;
    reg signed [31:0] p0 = 32'sd0, p1 = 32'sd0, p2 = 32'sd0, p3 = 32'sd0;

    always @(posedge clk) begin
        if (rst) begin
            c[0] <= 16'sd3;
            c[1] <= 16'sd7;
            c[2] <= 16'sd5;
            c[3] <= -16'sd2;
            x0   <= 16'sd0; x1 <= 16'sd0; x2 <= 16'sd0; x3 <= 16'sd0;
            p0   <= 32'sd0; p1 <= 32'sd0; p2 <= 32'sd0; p3 <= 32'sd0;
            acc  <= 36'sd0;
        end else begin
            if (load_c)
                c[cidx] <= cval;
            x0  <= din;
            x1  <= x0;
            x2  <= x1;
            x3  <= x2;
            p0  <= x0 * c[0];
            p1  <= x1 * c[1];
            p2  <= x2 * c[2];
            p3  <= x3 * c[3];
            acc <= acc + {{4{p0[31]}}, p0} + {{4{p1[31]}}, p1}
                       + {{4{p2[31]}}, p2} + {{4{p3[31]}}, p3};
        end
    end

    assign dout = acc[19:4];
endmodule

module fir_mac (
    input  wire       clk,
    output wire [5:0] led
);
    // Power-on reset held for 16 clocks after configuration.
    reg [3:0] por_cnt = 4'd0;
    wire      rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    // Deterministic 16-bit LFSR stimulus + occasional runtime coefficient updates so
    // synthesis preserves all four 16x16 multipliers as real DSP/arithmetic blocks.
    reg [15:0] lfsr = 16'hACE1;
    reg [5:0]  step = 6'd0;
    always @(posedge clk) begin
        if (rst) begin
            lfsr <= 16'hACE1;
            step <= 6'd0;
        end else begin
            lfsr <= {lfsr[14:0], lfsr[15] ^ lfsr[13] ^ lfsr[12] ^ lfsr[10]};
            step <= step + 6'd1;
        end
    end

    wire signed [35:0] acc;
    wire        [15:0] dout;
    fir_core u_fir (
        .clk(clk),
        .rst(rst),
        .load_c(&step[3:0]),
        .cidx(step[5:4]),
        .cval($signed(lfsr)),
        .din($signed({lfsr[7:0], lfsr[15:8]})),
        .acc(acc),
        .dout(dout)
    );

    // Tang Nano 20K LEDs are active-low.
    assign led = ~dout[15:10];
endmodule
