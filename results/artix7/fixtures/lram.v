module lram(input clk, input we, input [5:0] addr, input [7:0] din, output [7:0] dout);
    (* ram_style="distributed" *) reg [7:0] mem[0:63];
    integer j;
    initial for (j = 0; j < 64; j = j + 1)
        mem[j] = (j * 12345) ^ 16'h75AD;
    always @(posedge clk)
        if (we) mem[addr] <= din;
    assign dout = mem[addr];
endmodule
