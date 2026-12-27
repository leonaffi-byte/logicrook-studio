module i2c_demo(
    input wire clk, rst, inout wire scl, sda, output reg [7:0] led
);
    localparam [6:0] ADDR   = 7'h50;
    localparam [7:0] OFFSET = 8'h10;
    localparam [7:0] DATA   = 8'hA5;

    reg scl_low, sda_low;
    assign scl = scl_low ? 1'b0 : 1'bz;
    assign sda = sda_low ? 1'b0 : 1'bz;

    reg [3:0] st;
    reg [1:0] ph;
    reg [3:0] bitn;
    reg [7:0] sh, rx;

    localparam S_W_START=0, S_W_ADDR=1, S_W_OFF=2, S_W_DATA=3, S_W_STOP=4,
               S_R_START=5, S_R_ADDRW=6, S_R_OFF=7, S_R_RSTART=8, S_R_ADDRR=9,
               S_R_BYTE=10, S_R_STOP=11, S_DONE=12;

    always @(posedge clk) begin
        if (rst) begin
            st <= S_W_START; ph <= 0; bitn <= 0;
            scl_low <= 0; sda_low <= 0; led <= 8'h00; rx <= 8'h00; sh <= 8'h00;
        end else case (st)
            S_W_START, S_R_START, S_R_RSTART: begin
                case (ph)
                    0: begin sda_low <= 0; ph <= 1; end
                    1: begin scl_low <= 0; ph <= 2; end
                    2: begin sda_low <= 1; ph <= 3; end
                    3: begin
                        scl_low <= 1; ph <= 0; bitn <= 0;
                        if (st == S_W_START) begin sh <= {ADDR, 1'b0}; st <= S_W_ADDR; end
                        else if (st == S_R_START) begin sh <= {ADDR, 1'b0}; st <= S_R_ADDRW; end
                        else begin sh <= {ADDR, 1'b1}; st <= S_R_ADDRR; end
                    end
                endcase
            end
            S_W_ADDR, S_W_OFF, S_W_DATA, S_R_ADDRW, S_R_OFF, S_R_ADDRR: begin
                case (ph)
                    0: begin sda_low <= (bitn < 8) ? ~sh[7] : 1'b0; ph <= 1; end
                    1: begin scl_low <= 0; ph <= 2; end
                    2: begin scl_low <= 1; ph <= 0;
                        if (bitn == 8) begin
                            bitn <= 0;
                            case (st)
                                S_W_ADDR:  begin sh <= OFFSET; st <= S_W_OFF; end
                                S_W_OFF:   begin sh <= DATA;   st <= S_W_DATA; end
                                S_W_DATA:  st <= S_W_STOP;
                                S_R_ADDRW: begin sh <= OFFSET; st <= S_R_OFF; end
                                S_R_OFF:   st <= S_R_RSTART;
                                default:   st <= S_R_BYTE;
                            endcase
                        end else begin
                            sh <= {sh[6:0], 1'b0};
                            bitn <= bitn + 1'b1;
                        end
                    end
                endcase
            end
            S_R_BYTE: begin
                case (ph)
                    0: begin sda_low <= 1'b0; ph <= 1; end
                    1: begin scl_low <= 0; ph <= 2; end
                    2: begin
                        if (bitn < 8) rx <= {rx[6:0], sda};
                        scl_low <= 1; ph <= 0;
                        if (bitn == 8) begin bitn <= 0; st <= S_R_STOP; end
                        else bitn <= bitn + 1'b1;
                    end
                endcase
            end
            S_W_STOP, S_R_STOP: begin
                case (ph)
                    0: begin sda_low <= 1; ph <= 1; end
                    1: begin scl_low <= 0; ph <= 2; end
                    2: begin sda_low <= 0; ph <= 0;
                        if (st == S_W_STOP) st <= S_R_START;
                        else begin led <= rx; st <= S_DONE; end
                    end
                endcase
            end
            default: begin scl_low <= 0; sda_low <= 0; end
        endcase
    end
endmodule
