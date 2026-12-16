// One-hot grant and binary index for the lowest active request.
module priority_encoder(
    input wire [7:0] req,
    output wire [7:0] grant,
    output wire [2:0] index_out,
    output wire valid
);
    assign grant = req & (~req + 1'b1);
    assign valid = |req;
    assign index_out = {|(grant & 8'hf0), |(grant & 8'hcc), |(grant & 8'haa)};
endmodule
