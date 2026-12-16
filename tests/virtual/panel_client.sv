// A self-checking client for the interactive panel. Errors intentionally
// injected here must reach the activity log in the Rust integration test.
module client(
    input sys_clk, reset, rx,
    output tx, output [7:0] lights,
    output reg cs_n=1, output reg sck=0, output reg mosi=0, input miso,
    inout scl, sda,
    output reg ram_we=0, output reg [7:0] ram_addr=0, output reg [7:0] ram_din=0,
    input [7:0] ram_dout,
    input [7:0] gpio_in, output [7:0] gpio_out,
    output reg video_valid=0, output reg video_sof=0, output reg [7:0] video_rgb=0
);
    reg fault=0;
    assign tx=fault ? 0 : rx;
    assign gpio_out=~gpio_in;
    reg done=0;
    assign lights=done ? gpio_in : 0;
    reg sda_low=0, scl_low=0;
    assign sda=sda_low ? 1'b0 : 1'bz;
    assign scl=scl_low ? 1'b0 : 1'bz;
    task tick;
        @(negedge sys_clk);
    endtask
    task start_bus;
        begin
            sda_low=0; tick;
            scl_low=0; tick;
            sda_low=1; tick;
            scl_low=1; tick;
        end
    endtask
    task stop_bus;
        begin
            sda_low=1; tick;
            scl_low=0; tick;
            sda_low=0; tick;
        end
    endtask
    task send(input [7:0] data,input ack);
        integer i;
        begin
            for(i=7;i>=0;i=i-1) begin
                sda_low=~data[i]; tick;
                scl_low=0; tick;
                scl_low=1; tick;
            end
            sda_low=0; tick;
            scl_low=0; tick;
            if(sda !== ~ack) $fatal(1,"I2C ACK mismatch");
            scl_low=1; tick;
        end
    endtask
    task read_check(input [7:0] expected,input ack);
        integer i;
        begin
            sda_low=0;
            for(i=7;i>=0;i=i-1) begin
                scl_low=0; tick;
                if(sda !== expected[i]) $fatal(1,"I2C data mismatch");
                scl_low=1; tick;
            end
            sda_low=ack; tick;
            scl_low=0; tick;
            scl_low=1; tick;
            sda_low=0; tick;
        end
    endtask
    integer j;
    initial begin
        wait(!reset);
        tick;
        if (gpio_in !== 8'h96) $fatal(1,"GPIO");
        ram_addr=42; ram_din=57; ram_we=1;
        tick;
        if (ram_dout !== 0) $fatal(1,"RAM read before write");
        ram_we=0; tick;
        if (ram_dout !== 57) $fatal(1,"RAM storage");
        ram_addr='x; tick;
        if (ram_dout !== 8'hxx) $fatal(1,"Expected unknown");
        ram_addr=0;
        cs_n=0; tick;
        for(j=0;j<15;j=j+1) begin
            mosi=~j[0]; tick;
            sck=1; tick;
            if(miso !== mosi) $fatal(1,"SPI data mismatch");
            sck=0; tick;
        end
        cs_n=1; tick;
        if(miso !== 1'bz) $fatal(1,"SPI idle");
        start_bus; send(8'ha4,0); stop_bus;
        start_bus; send(8'ha0,1); send(8'hff,1);
        send(8'hde,1); send(8'had,1); stop_bus;
        start_bus; send(8'ha0,1); send(8'hff,1);
        start_bus; send(8'ha1,1);
        read_check(8'hde,1); read_check(8'had,0); stop_bus;
        fault=1;
        repeat (90) tick;
        fault=0;
        video_valid=1; video_sof=1; tick;
        for(j=0;j<3072;j=j+1) begin
            video_sof=(j==0);
            video_rgb=j[7:0];
            tick;
        end
        video_valid=0;
        done=1;
    end
endmodule
