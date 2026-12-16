// Route one ready/valid stream to one of two destinations. Hold route until transfer.
module stream_demux(
    input wire [7:0] data_in,
    input wire valid_in,
    input wire route,
    input wire ar,
    input wire br,
    output wire ready_out,
    output wire [7:0] a,
    output wire av,
    output wire [7:0] b,
    output wire bv
);
    assign a = data_in;
    assign b = data_in;
    assign av = valid_in && !route;
    assign bv = valid_in && route;
    assign ready_out = route ? br : ar;
endmodule
