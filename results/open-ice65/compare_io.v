// Bidirectional pad, tri-state, memory and set/reset comparison on the control die.
module tb;
    reg clk=0,en=0,stim=0;
    wire a,b;
    tri r1,r2;
    integer i;
`ifdef PADS
    assign r1=en ? 1'bz : stim;
    assign r2=en ? 1'bz : stim;
`else
    assign r1=stim;
    assign r2=stim;
`endif
    top rtl(.clk(clk),.en(en),.rst(r1),.led(a));
    chip gate(.clk(clk),.en(en),.rst(r2),.led(b));
    initial begin
        for(i=0;i<2400;i=i+1) begin
            #2 en=i%5!=3;
            stim=i%7<2;
            #3 clk=1;
            #4;
            if(i>1 && (a!==b || r1!==r2 || a===1'bx))
                $fatal(1,"cycle %d got %b expected %b",i,b,a);
            #1 clk=0;
        end
        $display("Matched 2400 cycles");
    end
endmodule
