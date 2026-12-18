// Drives the library peripherals over their bus as the system core does. ops.txt holds
// "op slot address lanes data" in hex: 0 write, 1 read, 2 wait clocks, 3 drive the UART line,
// 4 drive GPIO pins {mask, value}, 5 UART device {answer, divider}, 6 SPI device mode,
// 7 I2C device {stuck, stretch}, 8 wait for the block's interrupt, 9 reset.
`timescale 1ns/1ps
module peripherals_tb;
    reg clk=0;
    always #5 clk=~clk;
    integer cycle=0;
    always @(posedge clk) cycle <= cycle+1;
    reg rst=1, we=0;
    reg [6:1] stb=0;
    reg [11:0] adr=0;
    reg [3:0] sel=0;
    reg [31:0] wdata=0;
    wire [31:0] rdata [1:6];
    wire [6:1] ack, irq;

    wire [7:0] pins;
    reg [7:0] drive=0, level=0;
    genvar g;
    generate for (g=0;g<8;g=g+1) begin: outside
        assign pins[g]=drive[g] ? level[g] : 1'bz;
        pulldown(pins[g]);
    end endgenerate
    wire [3:0] leds, none;
    ff_system_gpio #(.WIDTH(8)) gpio(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[1]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[1]),.wb_ack(ack[1]),.irq(irq[1]),.pins(pins),.out());
    ff_system_gpio #(.WIDTH(4),.LEDS(1)) lamp(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[6]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[6]),.wb_ack(ack[6]),.irq(irq[6]),.pins(none),.out(leds));

    wire tx, answer_line;
    reg line=1, answer=0;
    reg [15:0] divider=16;
    ff_system_uart #(.DIVIDER(16)) uart(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[2]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[2]),.wb_ack(ack[2]),.irq(irq[2]),.rx(line & answer_line),.tx(tx));
    uart_device far(.clk(clk),.divider(divider),.answer(answer),.rx(tx),.tx(answer_line));

    wire sck, mosi, miso, cs_n;
    reg [1:0] mode=0;
    pullup(miso);
    ff_system_spi spi(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[3]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[3]),.wb_ack(ack[3]),.irq(irq[3]),
        .sck(sck),.mosi(mosi),.miso(miso),.cs_n(cs_n));
    spi_device flash(.clk(clk),.mode(mode),.sck(sck),.mosi(mosi),.cs_n(cs_n),.miso(miso));

    wire scl, sda;
    reg [15:0] stretch=0;
    reg stuck=0;
    pullup(scl);
    pullup(sda);
    ff_system_i2c #(.QUARTER(8)) i2c(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[4]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[4]),.wb_ack(ack[4]),.irq(irq[4]),.scl(scl),.sda(sda));
    i2c_device sensor(.clk(clk),.stretch(stretch),.stuck(stuck),.scl(scl),.sda(sda));

    wire [2:0] pwm;
    ff_system_pwm #(.CHANNELS(3),.BITS(8)) fans(.clk(clk),.rst(rst),.wb_cyc(|stb),.wb_stb(stb[5]),.wb_we(we),.wb_adr(adr),
        .wb_sel(sel),.wb_dat_w(wdata),.wb_dat_r(rdata[5]),.wb_ack(ack[5]),.irq(irq[5]),.pins(pwm));

    // The time and value of every change of the pins and interrupts.
    wire [29:0] watched={irq,pwm,leds,scl,sda,sck,mosi,cs_n,tx,pins,1'b0};
    reg [29:0] last=30'bx;
    always @(negedge clk) if (watched!==last) begin
        $display("C %0d %b",cycle,watched);
        last=watched;
    end

    integer file, op, slot, limit;
    reg [31:0] a, lanes, data, value;
    task access;
        begin
            @(posedge clk);
            stb[slot]<=1; adr<=a[11:0]; sel<=lanes[3:0]; wdata<=data; we<=op==0;
            limit=0;
            @(negedge clk);
            while (!ack[slot] && limit<256) begin
                limit=limit+1;
                @(negedge clk);
            end
            if (limit==256) $display("E no answer from slot %0d at %0d",slot,cycle);
            if ((ack & ~(6'd1<<(slot-1)))!=0) $display("E another block answered at %0d",cycle);
            value=rdata[slot];
            @(posedge clk);
            stb<=0; we<=0; adr<=12'hxxx; wdata<=32'hx; sel<=4'hx;
            @(negedge clk);
            @(negedge clk);
            if (ack!=0) $display("E slot %0d answered twice at %0d",slot,cycle);
            if (op==1) $display("R %0d %08x",cycle,value);
        end
    endtask
    initial begin
        repeat (20) @(posedge clk);
        rst<=0;
        file=$fopen("ops.txt","r");
        while ($fscanf(file,"%h %h %h %h %h",op,slot,a,lanes,data)==5) case (op)
            0, 1: access;
            2: repeat (data) @(posedge clk);
            3: line<=data[0];
            4: begin drive<=data[15:8]; level<=data[7:0]; end
            5: begin divider<=data[15:0]; answer<=data[16]; end
            6: mode<=data[1:0];
            7: begin stretch<=data[15:0]; stuck<=data[16]; end
            8: begin
                limit=0;
                while (!irq[slot] && limit<3000000) begin
                    limit=limit+1;
                    @(posedge clk);
                end
                if (limit==3000000) $display("E no interrupt from slot %0d",slot);
            end
            9: begin rst<=1; repeat (data) @(posedge clk); rst<=0; end
            default: $display("E bad op %0d",op);
        endcase
        repeat (4) @(posedge clk);
        $finish;
    end
endmodule
