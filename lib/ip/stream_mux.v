// Two-input ready/valid selector. Hold select_in stable until transfer.
module stream_mux(
    input wire [7:0] a,
    input wire av,
    input wire [7:0] b,
    input wire bv,
    input wire select_in,
    input wire ready_in,
    output wire [7:0] data_out,
    output wire valid_out,
    output wire ar,
    output wire br
);
    assign data_out = select_in ? b : a;
    assign valid_out = select_in ? bv : av;
    assign ar = ready_in && !select_in;
    assign br = ready_in && select_in;
endmodule
