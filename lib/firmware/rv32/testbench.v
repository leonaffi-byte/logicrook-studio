module tb_FPGAFLOW_TOP;
    reg clk=0;
    always #5 clk=~clk;
    wire [7:0] led;
    wire tx;
    FPGAFLOW_TOP #(.CLKS_PER_BIT(8)) dut(.clk(clk),.led(led),.uart_tx(tx));
    localparam [79:0] MESSAGE={"FPGAFlow",8'h0d,8'h0a};
    reg [7:0] data;
    integer i,j;
    always @(posedge clk) if (dut.resetn && dut.trap) $fatal(1,"CPU trapped");
    initial begin
        @(posedge dut.resetn);
        wait(dut.valid);
        if (dut.address!==0) $fatal(1,"Wrong reset vector");
        for(i=0;i<10;i=i+1) begin
            @(negedge tx);
            repeat(4) @(posedge clk);
            if(tx!==0) $fatal(1,"Bad start");
            for(j=0;j<8;j=j+1) begin
                repeat(8) @(posedge clk);
                data[j]=tx;
            end
            repeat(8) @(posedge clk);
            if(tx!==1 || data!==MESSAGE[79-8*i -: 8]) $fatal(1,"Bad UART byte %d",i);
            $write("%c",data);
        end
        if(led!==8'ha5 || dut.ram[0]!==32'ha5) $fatal(1,"RAM or GPIO mismatch");
        $display("PASS: boot, RAM, LED register and 10 UART bytes");
        $finish;
    end
    initial #500000 $fatal(1,"Timeout");
endmodule
