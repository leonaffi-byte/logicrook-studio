// Functional model for equal-width single-port RAMB18E1 and RAMB36E1. The importer
// checks mode, widths, write enables, resets and the inactive B port.
module FPGAFLOW_X7_BRAM #(
    parameter integer HALVES = 1,
    parameter [16384*HALVES-1:0] DATA = 0,
    parameter [2048*HALVES-1:0] PARITY = 0,
    parameter [18*HALVES-1:0] INIT_A = 0, INIT_B = 0,
    parameter integer WIDTH = 18,
    parameter WRITE_MODE = "READ_FIRST"
) (
    input CLKARDCLK, ENARDEN,
    input [11+2*HALVES:0] ADDRARDADDR,
    input [16*HALVES-1:0] DIADI,
    input [2*HALVES-1:0] DIPADIP, WEA,
    output [16*HALVES-1:0] DOADO,
    output [2*HALVES-1:0] DOPADOP,
    output [16*HALVES-1:0] DOBDO, output [2*HALVES-1:0] DOPBDOP
);
    localparam LANES = WIDTH == 36 ? 4 : WIDTH == 18 ? 2 : 1;
    localparam BITS = WIDTH >= 9 ? 8 : WIDTH;
    localparam WORD = LANES * BITS;
    // Keep the storage byte-addressed even for 1-, 2- and 4-bit ports.
    // The address width drops the constant high cascade pin on RAMB36E1.
    localparam DEPTH = 2048 * HALVES / LANES;
    wire [$clog2(DEPTH)-1:0] address = ADDRARDADDR / (8 * LANES);
    wire [2:0] pos = (ADDRARDADDR[2:0] / BITS) * BITS;
    // Leave inactive pins unknown so that a use of them cannot pass simulation.
    if (WORD < 16*HALVES) assign DOADO[16*HALVES-1:WORD] = 'bx;
    if (WIDTH < 9) assign DOPADOP = 'bx;
    else if (LANES < 2*HALVES) assign DOPADOP[2*HALVES-1:LANES] = 'bx;
    assign {DOPBDOP,DOBDO} = INIT_B;
    genvar lane;
    for (lane=0; lane<LANES; lane=lane+1) begin : bank
        localparam OFFSET = lane * BITS;
        reg [8:0] mem [0:DEPTH-1];
        reg [BITS:0] q;
        wire [BITS:0] d = {DIPADIP[lane],DIADI[OFFSET+:BITS]};
        wire [8:0] previous = mem[address];
        assign DOADO[OFFSET+:BITS] = q[BITS-1:0];
        if (WIDTH >= 9) assign DOPADOP[lane] = q[BITS];
        // Materialize each parameter once. Re-indexing a 32K-bit literal
        // in the loop makes VVP rebuild the whole vector for every byte.
        reg [16384*HALVES-1:0] init_data;
        reg [2048*HALVES-1:0] init_parity;
        integer i;
        initial begin
            init_data = DATA;
            init_parity = PARITY;
            q = {INIT_A[16*HALVES+lane],INIT_A[OFFSET+:BITS]};
            for (i=0; i<DEPTH; i=i+1) begin
                mem[i] = {init_parity[LANES*i+lane],init_data[8*(LANES*i+lane)+:8]};
            end
        end
        always @(posedge CLKARDCLK) if (ENARDEN) begin
            if (WEA[lane]) begin
                if (WIDTH >= 9) mem[address] <= d;
                else mem[address][pos+:BITS] <= d[BITS-1:0];
            end
            if (WRITE_MODE == "WRITE_FIRST" && WEA[lane])
                q <= d;
            else if (WRITE_MODE != "NO_CHANGE" || !(|WEA))
                q <= {previous[8],previous[pos+:BITS]};
        end
    end
endmodule

// Single-clock, one-writer READ_FIRST configurations. The importer verifies
// identical clock nets, all write enables, widths, no reset and no ECC.
// Both clock pins remain visible to the hard-block equivalence check.
module FPGAFLOW_X7_BRAM_DUAL #(
    parameter integer HALVES = 1,
    parameter [16384*HALVES-1:0] DATA = 0,
    parameter [2048*HALVES-1:0] PARITY = 0,
    parameter [18*HALVES-1:0] INIT_A = 0, INIT_B = 0,
    parameter integer WIDTH = 18,
    parameter WRITE_MODE = "READ_FIRST",
    parameter WRITE_A = 0, WIDE = 0
) (
    input CLKARDCLK, CLKBWRCLK, ENARDEN, ENBWREN,
    input [11+2*HALVES:0] ADDRARDADDR, ADDRBWRADDR,
    input [16*HALVES-1:0] DIADI, DIBDI,
    input [2*HALVES-1:0] DIPADIP, DIPBDIP, WEA,
    input [4*HALVES-1:0] WEBWE,
    output [16*HALVES-1:0] DOADO, DOBDO,
    output [2*HALVES-1:0] DOPADOP, DOPBDOP
);
    localparam LANES = WIDTH / 9;
    localparam DEPTH = 2048 * HALVES / LANES;
    localparam N = 2 * HALVES;
    wire [$clog2(DEPTH)-1:0] a = ADDRARDADDR / (8 * LANES);
    wire [$clog2(DEPTH)-1:0] b = ADDRBWRADDR / (8 * LANES);
    wire [16*N-1:0] data_in = {DIBDI, DIADI};
    wire [2*N-1:0] parity_in = {DIPBDIP, DIPADIP};
    if (WRITE_A) assign {DOPADOP,DOADO} = 'bx;
    if (LANES < N) begin
        assign DOBDO[8*N-1:8*LANES] = 'bx;
        assign DOPBDOP[N-1:LANES] = 'bx;
    end
    genvar lane;
    for (lane=0; lane<LANES; lane=lane+1) begin : bank
        localparam SRC = WIDE || WRITE_A ? lane : lane + N;
        localparam IDX = lane % N;
        reg [8:0] mem [0:DEPTH-1];
        reg [8:0] qa, qb;
        reg [16384*HALVES-1:0] init_data;
        reg [2048*HALVES-1:0] init_parity;
        integer i;
        initial begin
            init_data = DATA;
            init_parity = PARITY;
            qa = {INIT_A[8*N+IDX], INIT_A[8*IDX+:8]};
            qb = {INIT_B[8*N+IDX], INIT_B[8*IDX+:8]};
            for (i=0; i<DEPTH; i=i+1)
                mem[i] = {init_parity[LANES*i+lane], init_data[8*(LANES*i+lane)+:8]};
        end
        wire [8:0] d = {parity_in[SRC], data_in[8*SRC+:8]};
        // The nonblocking write leaves the previous word visible to both
        // readers on an enabled same-address read/write edge.
        always @(posedge CLKARDCLK) begin
            if (WRITE_A) begin
                if (ENARDEN && WEA[IDX]) mem[a] <= d;
            end else if (ENBWREN && WEBWE[lane]) mem[b] <= d;
            if (ENARDEN) qa <= mem[a];
            if (WIDE) begin
                if (ENARDEN) qb <= mem[a];
            end else if (ENBWREN) qb <= mem[b];
        end
        if (!WRITE_A && lane < N)
            assign {DOPADOP[IDX], DOADO[8*IDX+:8]} = qa;
        if (!WIDE || lane >= N)
            assign {DOPBDOP[IDX], DOBDO[8*IDX+:8]} = qb;
    end
endmodule
