module pl_tb;
    reg aclk=0,aresetn=0;
    reg [11:0] awaddr=0,araddr=0;
    reg [31:0] wdata=0;
    reg [3:0] wstrb=0;
    reg awvalid=0,wvalid=0,arvalid=0,bready=0,rready=0;
    wire awready,wready,arready,bvalid,rvalid;
    wire [1:0] bresp,rresp;
    wire [31:0] rdata;
    wire [7:0] leds;
    ff_pl_regs dut(.*);
    always #5 aclk=~aclk;
    task tick; @(negedge aclk); endtask
    task addr(input [11:0] a);
        begin
            if (!awready) $fatal(1,"Address not ready");
            awaddr=a; awvalid=1; tick; awvalid=0;
        end
    endtask
    task data(input [31:0] d,input [3:0] s);
        begin
            if (!wready) $fatal(1,"Data not ready");
            wdata=d; wstrb=s; wvalid=1; tick; wvalid=0;
        end
    endtask
    task ack(input [1:0] response);
        begin
            tick;
            repeat (3) begin
                if (!bvalid || bresp!==response || awready || wready) $fatal(1,"Write backpressure");
                tick;
            end
            bready=1; tick; bready=0;
            if (bvalid) $fatal(1,"Stale response");
        end
    endtask
    task read(input [11:0] a,input [31:0] expected,input [1:0] response);
        begin
            if (!arready) $fatal(1,"Read not ready");
            araddr=a; arvalid=1; tick; arvalid=0;
            repeat (3) begin
                if (!rvalid || rdata!==expected || rresp!==response || arready)
                    $fatal(1,"Read mismatch at offset %h",a);
                tick;
            end
            rready=1; tick; rready=0;
        end
    endtask
    integer file,op,rc;
    reg [31:0] offset,value;
    initial begin
        tick; tick;
        if (awready || arready || wready || bvalid || rvalid || leds!==0) $fatal(1,"Reset");
        aresetn=1; tick;
        read(4,0,0);
        file=$fopen("trace.txt","r");
        if (!file) $fatal(1,"Missing PS trace");
        for (integer n=0;n<3;n=n+1) begin
            rc=$fscanf(file,"%d %h %h",op,offset,value);
            if (rc!=3) $fatal(1,"Bad trace");
            if (op==0) read(offset,value,0);
            else begin data(value,15); tick; addr(offset); ack(0); end
        end
        $fclose(file);
        if (leds!==8'ha5) $fatal(1,"PS trace did not drive LEDs");
        addr(4); tick; data(8'hcc,14); ack(0); read(4,8'ha5,0);
        addr(0); data(123,15); ack(2); read(0,32'h46465031,0);
        read(8,0,2);
        data(1,1); aresetn=0; tick; aresetn=1; tick;
        if (leds!==0 || !wready || bvalid) $fatal(1,"Partial write survived reset");
        fork addr(4); data(8'h55,1); join
        ack(0); read(4,8'h55,0);
        $display("PASS: processor trace, reset, strobes, errors and backpressure");
        $finish;
    end
    initial #20000 $fatal(1,"Timeout");
endmodule
