// Compare an independently decoded IceStorm netlist with the counter RTL.
module tb;
    reg clk=0,en=1,rst=1;
    wire a,b;
    chip gate(.clk(clk),.rst(rst),.en(en),.led(a));
    top rtl(.clk(clk),.rst(rst),.en(en),.led(b));
    integer i;
    initial begin
        for(i=0;i<2400;i=i+1) begin
            #5 clk=1;
            #5 clk=0;
            if(a!==b || a===1'bx) $fatal(1,"cycle %d got %b expected %b",i,a,b);
            en=i%7!=3;
            rst=i%173==172;
        end
        $display("Matched 2400 counter cycles");
    end
endmodule
