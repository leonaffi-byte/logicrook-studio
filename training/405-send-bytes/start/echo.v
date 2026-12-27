module echo(input sys_clk, input rx, output tx, output [7:0] lights);
    assign tx = rx;
    assign lights = {8{rx}};
endmodule
