// Simulated devices for the system's serial buses. They share no code with the masters.
`timescale 1ns/1ps

// A memory at one I2C address: the first byte written sets the pointer. After each byte it can
// hold the clock low, for `stretch` clocks or, with `stuck`, for ever.
module i2c_device #(parameter [6:0] ADDRESS=7'h50)(
    input wire clk, input wire [15:0] stretch, input wire stuck, inout wire scl, inout wire sda
);
    localparam IDLE=0, ADDR=1, WRITE=2, READ=3;
    reg [7:0] store [0:255];
    reg [7:0] pointer=0, shift=0;
    reg [1:0] mode=IDLE;
    reg [3:0] count=0;
    reg scl_was=1, sda_was=1, rose=0, pull_sda=0, pointed=0, acked=0;
    reg [15:0] hold=0;
    integer i;
    initial for (i=0;i<256;i=i+1) store[i]=i^8'hC3;
    assign sda=pull_sda ? 1'b0 : 1'bz;
    assign scl=hold!=0 || stuck ? 1'b0 : 1'bz;
    wire c=scl!==1'b0, d=sda!==1'b0;
    always @(posedge clk) begin
        scl_was <= c;
        sda_was <= d;
        if (hold!=0) hold <= hold-1'b1;
        if (c && scl_was && sda_was && !d) begin
            $display("I start");
            mode <= ADDR; count <= 0; rose <= 0; pull_sda <= 0; pointed <= 0;
        end else if (c && scl_was && !sda_was && d) begin
            $display("I stop");
            mode <= IDLE; pull_sda <= 0;
        end else if (c && !scl_was) begin
            rose <= 1;
            if (count<8) shift <= {shift[6:0],d};
            else acked <= !d;
        end else if (!c && scl_was && rose && mode!=IDLE) begin
            rose <= 0;
            count <= count==8 ? 4'd0 : count+1'b1;
            if (count==7) begin
                hold <= stretch;
                pull_sda <= 0;
                if (mode==ADDR) begin
                    $display("I address %02x",shift);
                    pull_sda <= shift[7:1]==ADDRESS;
                end else if (mode==WRITE) begin
                    $display("I write %02x",shift);
                    pull_sda <= 1;
                    if (pointed) begin
                        store[pointer] <= shift;
                        pointer <= pointer+1'b1;
                    end else pointer <= shift;
                    pointed <= 1;
                end
            end else if (count==8) begin
                pull_sda <= 0;
                if (mode==ADDR && shift[7:1]!=ADDRESS) mode <= IDLE;
                else if (mode==ADDR && !shift[0]) mode <= WRITE;
                else if (mode==ADDR || (mode==READ && acked)) begin
                    mode <= READ;
                    pull_sda <= !store[pointer][7];
                end else if (mode==READ) begin
                    $display("I last");
                    mode <= IDLE;
                end
                if (mode==READ) pointer <= pointer+1'b1;
                if (mode==READ && acked) pull_sda <= !store[pointer+8'd1][7];
            end else if (mode==READ) pull_sda <= !store[pointer][6-count];
        end
    end
endmodule

// Answers 3C to the first byte after selection, then each byte it got, inverted.
module spi_device(input wire clk, input wire [1:0] mode, input wire sck, input wire mosi, input wire cs_n, output wire miso);
    reg was=0, selected=0, data=0;
    reg [7:0] in=0, out=8'h3C;
    reg [2:0] count=0;
    assign miso=cs_n ? 1'bz : data;
    wire leading=was==mode[1] && sck!=mode[1], trailing=was!=mode[1] && sck==mode[1];
    always @(posedge clk) begin
        was <= sck;
        selected <= !cs_n;
        if (cs_n) begin
            count <= 0;
            out <= 8'h3C;
        end else if (!selected) begin
            if (!mode[0]) data <= out[7];
        end else begin
            if (mode[0] ? trailing : leading) begin
                in <= {in[6:0],mosi};
                count <= count+1'b1;
                if (count==7) begin
                    $display("P %02x",{in[6:0],mosi});
                    out <= ~{in[6:0],mosi};
                end
            end
            if (mode[0] ? leading : trailing) data <= out[3'd7-count];
        end
    end
endmodule

// Prints each byte and can answer with the other letter case.
module uart_device(input wire clk, input wire [15:0] divider, input wire answer, input wire rx, output reg tx);
    integer k, j, tail=0, head=0;
    reg [7:0] got;
    reg [7:0] queue [0:255];
    initial tx=1;
    always begin
        @(negedge rx);
        repeat (divider/2) @(posedge clk);
        if (rx===0) begin
            for (k=0;k<8;k=k+1) begin
                repeat (divider) @(posedge clk);
                got[k]=rx;
            end
            repeat (divider) @(posedge clk);
            $display("U %02x %0d",got,rx);
            queue[head%256]=got^8'h20;
            if (answer) head=head+1;
        end
    end
    always begin
        @(posedge clk);
        if (tail!=head) begin
            tx=0;
            repeat (divider) @(posedge clk);
            for (j=0;j<8;j=j+1) begin
                tx=queue[tail%256][j];
                repeat (divider) @(posedge clk);
            end
            tx=1;
            repeat (divider) @(posedge clk);
            tail=tail+1;
        end
    end
endmodule
