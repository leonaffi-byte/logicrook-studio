// The system's serial link and the live analyzer on one transmit line, as a debug build of a system
// connects them. Offset after offset, the link gets a byte of text, or a command, around the clock in
// which the analyzer starts to send. Both must arrive whole. Text is the number of the round.
`timescale 1ns/1ps
module joined_tb;
    localparam CPB=8, ROUNDS=64;
    reg clk=0;
    always #5 clk=~clk;
    reg rst=1;
    reg analyzer_rx=1, system_rx=1;
    wire system_tx, analyzer_tx, system_busy, analyzer_busy;
    wire tx=system_tx&analyzer_tx;
    reg [7:0] text=0;
    reg text_valid=0;
    wire text_ready;
    ff_system_link #(.CLKS_PER_BIT(CPB)) link(
        .interface_hash(64'd0),.source_hash(64'd0),
        .clk(clk),.rst(rst),.rx(system_rx),.hold(analyzer_busy),.tx(system_tx),.busy(system_busy),
        .stop(),.mem_write(),.mem_addr(),.mem_wdata(),.mem_rdata(32'd0),
        .exited(1'b0),.trapped(1'b0),.faulted(1'b0),.exit_code(8'd0),.cpu_addr(32'd0),
        .text_out(text),.text_out_valid(text_valid),.text_out_ready(text_ready),.text_in(),.text_in_valid());
    ff_live_scope #(.CLKS_PER_BIT(CPB),.DEPTH_LOG2(8)) scope(
        .clk(clk),.rx(analyzer_rx),.probes(8'd0),.tx(analyzer_tx),.hold(system_busy),.busy(analyzer_busy));

    integer received=0, k, same=0, round=0, kind, start;
    reg [7:0] got;
    always @(posedge clk) begin
        if (!system_tx && !analyzer_tx) $display("E both cores send in round %0d",round);
        if (text_valid && text_ready) text_valid <= 0;
        // Both want to send, and neither does yet.
        if (scope.reply && !scope.active && !link.active && link.tx_left==0 && (text_valid || link.reply)) same=same+1;
    end
    initial forever begin
        @(negedge tx);
        repeat (CPB/2) @(posedge clk);
        if (tx!==0) $display("E false start");
        for (k=0;k<8;k=k+1) begin
            repeat (CPB) @(posedge clk);
            got[k]=tx;
        end
        repeat (CPB) @(posedge clk);
        if (tx!==1) $display("E missing stop bit");
        $display("D %02x",got);
        received=received+1;
    end

    // Status commands of both cores. Each is 7 bytes without payload.
    reg [55:0] ask [0:1];
    reg [55:0] ask_analyzer, ask_system;
    initial begin
        $readmemh("ask.hex",ask);
        ask_analyzer=ask[0];
        ask_system=ask[1];
    end
    task send_analyzer;
        integer i, b;
        for (i=0;i<7;i=i+1) for (b=0;b<10;b=b+1) begin
            analyzer_rx = b==0 ? 1'b0 : b==9 ? 1'b1 : ask_analyzer[8*i+b-1];
            repeat (CPB) @(posedge clk);
        end
    endtask
    task send_system;
        integer i, b;
        for (i=0;i<7;i=i+1) for (b=0;b<10;b=b+1) begin
            system_rx = b==0 ? 1'b0 : b==9 ? 1'b1 : ask_system[8*i+b-1];
            repeat (CPB) @(posedge clk);
        end
    endtask

    initial begin
        repeat (40) @(posedge clk);
        rst=0;
        repeat (40) @(posedge clk);
        for (kind=0;kind<2;kind=kind+1) for (round=0;round<ROUNDS;round=round+1) begin
            start=received;
            fork
                begin
                    repeat (40) @(posedge clk);
                    send_analyzer;
                end
                if (kind==0) begin
                    // The reply starts within the last bit of the command.
                    repeat (40+70*CPB-40+round) @(posedge clk);
                    text <= round+8'h10;
                    text_valid <= 1;
                end else begin
                    repeat (8+round) @(posedge clk);
                    send_system;
                end
            join
            while (received<start+9+(kind==0 ? 1 : 13)) @(posedge clk);
            repeat (3*CPB) @(posedge clk);
        end
        $display("SAME %0d",same);
        $finish;
    end
    initial #20000000 begin
        $display("E stuck in round %0d",round);
        $finish;
    end
endmodule
