module top(input data, input enable, inout pad, output sampled);
    assign pad = enable ? data : 1'bz;
    assign sampled = pad;
endmodule
