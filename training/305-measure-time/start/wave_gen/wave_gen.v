module wave_gen(
    input clk,
    input rst,
    output reg pulse,
    output reg signed [7:0] sine,
    output reg [7:0] ramp,
    output reg [7:0] tag,
    output reg [7:0] phase_dbg
);
    reg [6:0] phase;
    reg [1:0] cycle;

    function signed [7:0] sine_lut(input [6:0] idx);
        case (idx)
            7'd0: sine_lut = 8'sd0;
            7'd1: sine_lut = 8'sd8;
            7'd2: sine_lut = 8'sd15;
            7'd3: sine_lut = 8'sd22;
            7'd4: sine_lut = 8'sd30;
            7'd5: sine_lut = 8'sd37;
            7'd6: sine_lut = 8'sd44;
            7'd7: sine_lut = 8'sd51;
            7'd8: sine_lut = 8'sd58;
            7'd9: sine_lut = 8'sd64;
            7'd10: sine_lut = 8'sd71;
            7'd11: sine_lut = 8'sd76;
            7'd12: sine_lut = 8'sd82;
            7'd13: sine_lut = 8'sd87;
            7'd14: sine_lut = 8'sd92;
            7'd15: sine_lut = 8'sd97;
            7'd16: sine_lut = 8'sd101;
            7'd17: sine_lut = 8'sd105;
            7'd18: sine_lut = 8'sd109;
            7'd19: sine_lut = 8'sd112;
            7'd20: sine_lut = 8'sd114;
            7'd21: sine_lut = 8'sd116;
            7'd22: sine_lut = 8'sd118;
            7'd23: sine_lut = 8'sd119;
            7'd24: sine_lut = 8'sd120;
            7'd25: sine_lut = 8'sd120;
            7'd26: sine_lut = 8'sd120;
            7'd27: sine_lut = 8'sd119;
            7'd28: sine_lut = 8'sd118;
            7'd29: sine_lut = 8'sd116;
            7'd30: sine_lut = 8'sd114;
            7'd31: sine_lut = 8'sd112;
            7'd32: sine_lut = 8'sd109;
            7'd33: sine_lut = 8'sd105;
            7'd34: sine_lut = 8'sd101;
            7'd35: sine_lut = 8'sd97;
            7'd36: sine_lut = 8'sd92;
            7'd37: sine_lut = 8'sd87;
            7'd38: sine_lut = 8'sd82;
            7'd39: sine_lut = 8'sd76;
            7'd40: sine_lut = 8'sd71;
            7'd41: sine_lut = 8'sd64;
            7'd42: sine_lut = 8'sd58;
            7'd43: sine_lut = 8'sd51;
            7'd44: sine_lut = 8'sd44;
            7'd45: sine_lut = 8'sd37;
            7'd46: sine_lut = 8'sd30;
            7'd47: sine_lut = 8'sd22;
            7'd48: sine_lut = 8'sd15;
            7'd49: sine_lut = 8'sd8;
            7'd50: sine_lut = 8'sd0;
            7'd51: sine_lut = -8'sd8;
            7'd52: sine_lut = -8'sd15;
            7'd53: sine_lut = -8'sd22;
            7'd54: sine_lut = -8'sd30;
            7'd55: sine_lut = -8'sd37;
            7'd56: sine_lut = -8'sd44;
            7'd57: sine_lut = -8'sd51;
            7'd58: sine_lut = -8'sd58;
            7'd59: sine_lut = -8'sd64;
            7'd60: sine_lut = -8'sd71;
            7'd61: sine_lut = -8'sd76;
            7'd62: sine_lut = -8'sd82;
            7'd63: sine_lut = -8'sd87;
            7'd64: sine_lut = -8'sd92;
            7'd65: sine_lut = -8'sd97;
            7'd66: sine_lut = -8'sd101;
            7'd67: sine_lut = -8'sd105;
            7'd68: sine_lut = -8'sd109;
            7'd69: sine_lut = -8'sd112;
            7'd70: sine_lut = -8'sd114;
            7'd71: sine_lut = -8'sd116;
            7'd72: sine_lut = -8'sd118;
            7'd73: sine_lut = -8'sd119;
            7'd74: sine_lut = -8'sd120;
            7'd75: sine_lut = -8'sd120;
            7'd76: sine_lut = -8'sd120;
            7'd77: sine_lut = -8'sd119;
            7'd78: sine_lut = -8'sd118;
            7'd79: sine_lut = -8'sd116;
            7'd80: sine_lut = -8'sd114;
            7'd81: sine_lut = -8'sd112;
            7'd82: sine_lut = -8'sd109;
            7'd83: sine_lut = -8'sd105;
            7'd84: sine_lut = -8'sd101;
            7'd85: sine_lut = -8'sd97;
            7'd86: sine_lut = -8'sd92;
            7'd87: sine_lut = -8'sd87;
            7'd88: sine_lut = -8'sd82;
            7'd89: sine_lut = -8'sd76;
            7'd90: sine_lut = -8'sd71;
            7'd91: sine_lut = -8'sd64;
            7'd92: sine_lut = -8'sd58;
            7'd93: sine_lut = -8'sd51;
            7'd94: sine_lut = -8'sd44;
            7'd95: sine_lut = -8'sd37;
            7'd96: sine_lut = -8'sd30;
            7'd97: sine_lut = -8'sd22;
            7'd98: sine_lut = -8'sd15;
            7'd99: sine_lut = -8'sd8;
            default: sine_lut = 8'sd0;
        endcase
    endfunction

    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            cycle <= 0;
            pulse <= 0;
            sine <= 0;
            ramp <= 0;
            tag <= "S";
            phase_dbg <= 0;
        end else begin
            pulse <= (phase == 7'd0);
            sine <= sine_lut(phase);
            ramp <= {1'b0, phase};
            phase_dbg <= {1'b0, phase};
            case (cycle)
                2'd0: tag <= "S";
                2'd1: tag <= "I";
                2'd2: tag <= "N";
                default: tag <= "E";
            endcase
            if (phase == 7'd99) begin
                phase <= 0;
                cycle <= cycle + 2'd1;
            end else begin
                phase <= phase + 7'd1;
            end
        end
    end
endmodule
