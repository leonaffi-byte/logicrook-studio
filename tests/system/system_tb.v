// Scripted host for a system. host.txt holds "op value" pairs:
// 0 send a byte, 1 wait clocks, 2 wait until this many device bytes arrived,
// 3 remember the device byte count, 4 wait until this many more bytes arrived.
// Build with -DTOP, -DCPB and -DLIMIT, the clocks that 2 and 4 may take.
// With -DROUTED, that module runs beside TOP on the same clock and host. It must equal TOP on every clock.
`timescale 1ns/1ps
module system_tb;
    reg clk=0;
    always #5 clk=~clk;
    reg rx=1;
    wire tx;
    integer cycle=0, received=0, mark=0;
    always @(posedge clk) cycle <= cycle+1;

`ifdef ROUTED
    wire [7:0] leds, routed_leds;
    wire routed_tx;
    `TOP dut(.clk(clk),.uart_rx(rx),.uart_tx(tx),.fade_leds(leds));
    `ROUTED routed(.clk(clk),.uart_rx(rx),.uart_tx(routed_tx),.fade_leds(routed_leds));
    always @(negedge clk) if (cycle>1 && {routed_tx,routed_leds}!=={tx,leds}) begin
        $display("E routed outputs differ at %0d: %b %b, RTL %b %b",cycle,routed_tx,routed_leds,tx,leds);
        $finish;
    end
`else
    `TOP dut(.clk(clk),.uart_rx(rx),.uart_tx(tx));
`endif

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
        $display("D %02x %0d",got,cycle);
        received=received+1;
    end

    integer host, op, value, i, deadline, target;
    reg [9:0] shift;
    initial begin
        host=$fopen("host.txt","r");
        while ($fscanf(host,"%d %d",op,value)==2) case (op)
            0: begin
                $display("S %02x %0d",value[7:0],cycle);
                shift={1'b1,value[7:0],1'b0};
                for (i=0;i<10;i=i+1) begin
                    rx=shift[i];
                    repeat (`CPB) @(posedge clk);
                end
            end
            1: repeat (value) @(posedge clk);
            3: mark=received;
            default: begin
                target=op==4 ? mark+value : value;
                deadline=cycle+`LIMIT;
                while (received<target && cycle<deadline) @(posedge clk);
                if (received<target) begin
                    $display("E waited for %0d bytes, have %0d",target,received);
                    $finish;
                end
            end
        endcase
        repeat (30*`CPB) @(posedge clk);
        $finish;
    end
endmodule
