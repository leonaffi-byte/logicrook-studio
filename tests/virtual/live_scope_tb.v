// Scripted host for ff_live_scope. host.txt holds "op value" pairs:
// 0 send a byte, 1 wait clocks, 2 wait until this many device bytes arrived.
// Build with -DWIDTH, -DDEPTH_LOG2, -DCPB, -DPERIOD, -DHASH. DUT can be replaced by a routed model.
`timescale 1ns/1ps
module live_scope_tb;
    reg clk=0;
    always #5 clk=~clk;
    reg rx=1;
    wire tx;
    integer cycle=0, received=0, armed=0;

    // Two slow signals for edges, then a shuffled counter so that windows are distinctive.
    reg [31:0] probes=0;
    reg [31:0] noise=32'h1ace_b00c;
    always @(posedge clk) begin
        cycle <= cycle+1;
        noise <= {noise[30:0],noise[31]^noise[21]^noise[1]^noise[0]};
        probes <= {noise[31:2],((cycle/61)%2)==1,((cycle/23)%2)==1};
    end

    ff_live_scope #(.WIDTH(`WIDTH),.DEPTH_LOG2(`DEPTH_LOG2),.CLKS_PER_BIT(`CPB),
        .PERIOD_PS(`PERIOD),.MAP_HASH(`HASH)) dut(
        .clk(clk),.rx(rx),.probes(probes[`WIDTH-1:0]),.tx(tx));

    integer trace;
    initial trace=$fopen("trace.txt","w");
    always @(negedge clk) begin
        $fwrite(trace,"%08x\n",probes);
        if (dut.state==1 && !armed) $display("A %0d",cycle);
        armed = dut.state==1;
    end

    reg [7:0] got;
    integer k;
    initial forever begin
        @(negedge tx);
        repeat (`CPB/2) @(posedge clk);
        if (tx!==0) $display("E false start at %0d",cycle);
        for (k=0;k<8;k=k+1) begin
            repeat (`CPB) @(posedge clk);
            got[k]=tx;
        end
        repeat (`CPB) @(posedge clk);
        if (tx!==1) $display("E missing stop bit at %0d",cycle);
        $display("D %02x",got);
        received=received+1;
    end

    integer host, op, value, i, deadline;
    reg [9:0] shift;
    initial begin
        host=$fopen("host.txt","r");
        repeat (40) @(posedge clk);
        while ($fscanf(host,"%d %d",op,value)==2) case (op)
            0: begin
                shift={1'b1,value[7:0],1'b0};
                for (i=0;i<10;i=i+1) begin
                    rx=shift[i];
                    repeat (`CPB) @(posedge clk);
                end
            end
            1: repeat (value) @(posedge clk);
            2: begin
                deadline=cycle+3000000;
                while (received<value && cycle<deadline) @(posedge clk);
                if (received<value) begin
                    $display("E waited for %0d bytes, have %0d",value,received);
                    $finish;
                end
            end
        endcase
        repeat (400*`CPB) @(posedge clk);
        $display("F %0d",dut.state);
        $finish;
    end
endmodule
