module bram(input clk, input we, input [9:0] addr, input [15:0] din, output reg [15:0] dout);
    (* ram_style="block" *) reg [15:0] mem[0:1023];
    integer j;
    initial for (j = 0; j < 1024; j = j + 1)
        mem[j] = (j * 12345) ^ 16'h75AD;
    always @(posedge clk) begin
        if (we) mem[addr] <= din;
        dout <= mem[addr];
    end
endmodule
