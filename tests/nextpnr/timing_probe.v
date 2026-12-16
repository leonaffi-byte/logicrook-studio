// Timing comparison only. Trial package pins do not describe a board.
// The feedback loop keeps carry, LUT and register paths observable with four pins.
module timing_probe(input wire clk, input wire rst, input wire din, output wire dout);
    reg [15:0] count = 16'h0001;
    reg [15:0] mix = 16'h0000;
    reg [15:0] state = 16'h0000;
    wire [15:0] terms = (count & {state[10:0], state[15:11]})
                       ^ ({mix[12:0], mix[15:13]} | {count[7:0], count[15:8]});
    wire [15:0] taps = (terms ^ {state[6:0], state[15:7]})
                      & (mix | {count[3:0], count[15:4]});

    always @(posedge clk) begin
        if (rst) begin
            count <= 16'h0001;
            mix <= 16'h0000;
            state <= 16'h0000;
        end else begin
            count <= count + {15'b0, (din ^ state[0])};
            mix <= {mix[14:0], din} ^ count;
            state <= taps ^ {mix[0], mix[15:1]} ^ {state[14:0], din};
        end
    end
    assign dout = state[15];
endmodule
