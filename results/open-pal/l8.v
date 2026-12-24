module top(input a, b, en, output y, z);
    assign y = en ? a ^ b : 1'bz;
    assign z = ~(a & b);
endmodule
