// Simulation only. Every interface is optional. Use one instance per bus.
// Drive at the falling edge so a synchronous DUT sees a stable 8N1 bit.
module ff_uart_host #(parameter DIV=8)(
    input clk, input wire signed [31:0] send_byte, output reg rx=1,
    input tx
);
    integer left=0;
    reg [9:0] frame;
    integer divider=0;
    always @(negedge clk) begin
        if (send_byte >= 0) begin
            if (left != 0) $display("BUS:UART busy, byte dropped");
            else begin
                frame = {1'b1,send_byte[7:0],1'b0};
                left = 10;
                divider = 0;
            end
        end
        if (left > 0) begin
            rx = frame[0];
            divider = divider + 1;
            if (divider == DIV) begin
                frame = frame >> 1;
                divider = 0;
                left = left - 1;
            end
        end else rx = 1;
    end

    reg [7:0] data;
    initial forever begin
        @(negedge tx);
        repeat (DIV / 2) @(posedge clk);
        if (tx === 0) begin
            repeat (8) begin
                repeat (DIV) @(posedge clk);
                data = {tx,data[7:1]};
            end
            repeat (DIV) @(posedge clk);
            if (tx === 1 && ^data !== 1'bx) $display("UART:%02x",data);
            else $display("BUS:UART framing error");
        end
    end
endmodule

module ff_spi_loop(input cs_n, sck, mosi, output miso);
    assign miso = cs_n ? 1'bz : mosi;
    reg [7:0] shift;
    integer bits=0;
    always @(posedge sck) if (cs_n === 0) begin
        shift = {shift[6:0],mosi};
        bits = bits + 1;
        if (bits == 8) begin
            $display("BUS:SPI %02x",shift);
            bits = 0;
        end
    end
    always @(posedge cs_n) begin
        if (bits != 0) $display("BUS:SPI incomplete byte (%0d bits)",bits);
        bits = 0;
    end
endmodule

// Open-drain byte store. First write byte selects the offset. A repeated
// START keeps that offset for a read. No stretching or write-cycle delay.
module ff_i2c_target(inout scl, sda);
    pullup(scl);
    pullup(sda);
    reg drive_low=0;
    assign sda = drive_low ? 1'b0 : 1'bz;
    localparam IDLE=0, ADDRESS=1, OFFSET=2, WRITE=3, READ=4;
    integer state=IDLE, bits=0;
    reg [7:0] memory [0:255];
    reg [7:0] pointer=0, shift;
    integer i;
    initial for (i=0;i<256;i=i+1) memory[i]=0;
    always @(negedge sda) if (scl === 1) begin
        state=ADDRESS;
        bits=0;
    end
    always @(posedge sda) if (scl === 1) begin
        state=IDLE;
        bits=0;
    end
    always @(posedge scl) if (state != IDLE) begin
        if (bits < 8) shift = {shift[6:0],sda};
        else if (state == READ) begin
            $display("BUS:I2C read [%02x] %02x",pointer,memory[pointer]);
            pointer=pointer+1;
            if (sda !== 0) state=IDLE;
        end
        bits=bits+1;
    end
    always @(negedge scl) if (state != IDLE) begin
        if (bits == 9) begin
            drive_low=0;
            bits=0;
            case (state)
                ADDRESS: state=shift[0] ? READ : OFFSET;
                OFFSET: begin pointer=shift; state=WRITE; end
                WRITE: begin
                    $display("BUS:I2C write [%02x] %02x",pointer,shift);
                    memory[pointer]=shift;
                    pointer=pointer+1;
                end
            endcase
        end
        if (bits == 8) begin
            if (state==ADDRESS && shift[7:1] !== 7'h50) begin
                $display("BUS:I2C NACK address %02x",shift[7:1]);
                state=IDLE;
            end
            drive_low=(state!=IDLE && state!=READ);
        end else if (state==READ) drive_low=~memory[pointer][7-bits];
    end
endmodule

module ff_panel_ram(input clk, we, input [7:0] addr, din, output reg [7:0] dout=0);
    reg [7:0] memory [0:255];
    integer i;
    initial for (i=0;i<256;i=i+1) memory[i]=0;
    always @(posedge clk) begin
        if (^addr === 1'bx || ^we === 1'bx) begin
            dout <= 'x;
            $display("BUS:RAM unknown address or write enable");
        end else begin
            dout <= memory[addr];
            if (we) begin
                memory[addr] <= din;
                $display("BUS:RAM write [%02x] %02x",addr,din);
            end
        end
    end
endmodule

// A tiny RGB332 stream sink. SOF and valid coincide at the top left pixel.
module ff_video_sink(input clk, valid, sof, input [7:0] rgb);
    reg [24575:0] pixels;
    integer count=-1;
    always @(posedge clk) if (valid) begin
        if (sof) begin
            if (count > 0) $display("BUS:Video short frame (%0d pixels)",count);
            count=0;
        end
        if (count >= 0) begin
            pixels[24575-count*8 -: 8]=rgb;
            count=count+1;
            if (count == 3072) begin
                $display("VIDEO:%h",pixels);
                count=-1;
            end
        end
    end
endmodule
