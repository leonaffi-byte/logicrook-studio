// LogicRook system: PicoRV32 with its memory, the bus to 15 blocks, and the system registers.
// Memory starts at 0. Block N of 1 to 15 is at 0x10000000 + N*0x1000. Registers at 0x10000000:
//   00 clock in Hz              read
//   04 console                  write sends a byte, waits while the last one is pending
//                               read takes a byte, or bit 31 is set when there is none
//   08 time, low word           read. Also latches the high word
//   0C time, high word          read
//   10 timer                    interrupt once the low word of the time reaches this value
//   14 interrupt enable         bit 0 timer, bits 1 to 15 blocks, bit 16 console
//   18 interrupts pending       read, same bits
//   1C exit                     write stops the processor with this code
// All interrupts reach the processor as irq 3. An access that nothing answers within 256 clocks
// stops the processor with its address still on the bus.
module ff_system_core #(
    parameter integer MEMORY_KB=8,
    parameter [31:0] CLOCK_HZ=32'd12000000,
    parameter [0:0] MUL_DIV=0,
    parameter [0:0] FAST_SHIFT=0,
    parameter PROGRAM="firmware.hex"
)(
    input wire clk,
    input wire rst,
    // loader
    input wire stop,
    input wire mem_write,
    input wire [15:2] mem_addr,
    input wire [31:0] mem_wdata,
    output wire [31:0] mem_rdata,
    output reg exited,
    output wire trapped,
    output reg faulted,
    output reg [7:0] exit_code,
    output wire [31:0] cpu_addr,
    // console
    output reg [7:0] text_out,
    output reg text_out_valid,
    input wire text_out_ready,
    input wire [7:0] text_in,
    input wire text_in_valid,
    // Wishbone B4 classic
    output reg wb_rst,
    output wire wb_cyc,
    output reg [15:1] wb_stb,
    output wire wb_we,
    output wire [11:0] wb_adr,
    output wire [3:0] wb_sel,
    output wire [31:0] wb_dat_w,
    input wire [15*32-1:0] wb_dat_r,
    input wire [15:1] wb_ack,
    input wire [15:1] irq
);
    localparam integer WORDS=MEMORY_KB*256;
    always @(posedge clk) wb_rst <= rst || stop;

    wire valid;
    wire [31:0] address, write_data;
    wire [3:0] strobe;
    reg ready;
    reg [31:0] read_data;
    reg interrupt, from_memory;
    wire [31:0] memory_data;
    assign cpu_addr=address;
    picorv32 #(
        .ENABLE_COUNTERS(0), .ENABLE_COUNTERS64(0), .BARREL_SHIFTER(FAST_SHIFT),
        .ENABLE_MUL(MUL_DIV), .ENABLE_DIV(MUL_DIV),
        .ENABLE_IRQ(1), .ENABLE_IRQ_TIMER(0), .LATCHED_IRQ(32'd0),
        .PROGADDR_RESET(32'h0), .PROGADDR_IRQ(32'h10), .STACKADDR(MEMORY_KB*1024)
    ) cpu (
        .clk(clk), .resetn(!wb_rst), .trap(trapped),
        .mem_valid(valid), .mem_ready(ready), .mem_addr(address), .mem_wdata(write_data),
        .mem_wstrb(strobe), .mem_rdata(from_memory ? memory_data : read_data),
        .irq({28'd0,interrupt,3'd0}),
        .pcpi_wr(1'b0), .pcpi_rd(32'd0), .pcpi_wait(1'b0), .pcpi_ready(1'b0)
    );

    // ---- memory, used by the loader while the processor is in reset
    wire loading = stop && wb_rst;
    wire in_memory = address[31:16]==0 && {1'b0,address[15:10]}<MEMORY_KB;
    wire access = valid && !ready && !wb_rst;
    wire [15:2] word = loading ? mem_addr : address[15:2];
    wire [31:0] new_word = loading ? mem_wdata : write_data;
    wire loadable = {1'b0,mem_addr[15:10]}<MEMORY_KB;
    wire [3:0] lanes = loading ? {4{mem_write && loadable}} : {4{access && in_memory}} & strobe;
    reg [31:0] memory [0:WORDS-1];
    reg [31:0] memory_out;
    initial $readmemh(PROGRAM,memory);
    integer n;
    always @(posedge clk) begin
        if (lanes==0) memory_out <= memory[word];
        for (n=0;n<4;n=n+1) if (lanes[n]) memory[word][8*n +: 8] <= new_word[8*n +: 8];
    end
    assign memory_data=memory_out;
    assign mem_rdata=memory_out;

    // ---- bus
    wire in_blocks = address[31:16]==16'h1000;
    wire [3:0] slot = address[15:12];
    wire system = access && in_blocks && slot==0;
    assign wb_cyc = access && in_blocks && slot!=0 && !faulted;
    assign wb_we = strobe!=0;
    assign wb_adr = {address[11:2],2'b00};
    assign wb_sel = strobe==0 ? 4'hf : strobe;
    assign wb_dat_w = write_data;
    integer s;
    reg block_ack;
    reg [31:0] block_data;
    always @* begin
        block_ack = 0;
        block_data = 32'd0;
        for (s=1;s<16;s=s+1) begin
            wb_stb[s] = wb_cyc && slot==s;
            if (slot==s) begin
                block_ack = wb_ack[s];
                block_data = wb_dat_r[32*(s-1) +: 32];
            end
        end
    end

    // ---- console input. The memory is read one clock ahead.
    reg [7:0] keys [0:255];
    reg [7:0] key, key_in, key_out;
    reg have_key;
    always @(posedge clk) begin
        if (text_in_valid) keys[key_in] <= text_in;
        key <= keys[key_out];
    end

    // ---- system registers
    reg [63:0] now;
    reg [31:0] now_high, timer, late;
    reg timer_set, timer_due;
    reg [16:0] enable;
    wire [16:0] pending = {have_key,irq,timer_due};
    wire writing = system && strobe!=0;
    wire [2:0] register = address[4:2];
    wire send = writing && register==1;
    wire leaving = writing && register==7;
    // The comparison needs one clock after a new value before it counts.
    reg [1:0] timer_wait_bits;
    wire timer_wait = timer_wait_bits[1];
    always @(posedge clk) timer_wait_bits <= wb_rst ? 2'd0 : writing && register==4 ? 2'd1 :
        timer_wait_bits==2'd1 ? 2'd2 : 2'd0;
    reg [7:0] waited;
    always @(posedge clk) begin
        ready <= 0;
        if (wb_rst) begin
            now <= 0;
            timer_set <= 0;
            timer_due <= 0;
            enable <= 0;
            interrupt <= 0;
            exited <= 0;
            faulted <= 0;
            waited <= 0;
            key_in <= 0;
            key_out <= 0;
            have_key <= 0;
            text_out_valid <= 0;
            from_memory <= 0;
        end else begin
            now <= now+1'b1;
            late <= now[31:0]-timer;
            timer_due <= timer_set && !late[31];
            interrupt <= (pending & enable)!=0;
            have_key <= key_in!=key_out;
            if (text_in_valid && key_in+1'b1!=key_out) key_in <= key_in+1'b1;
            if (text_out_ready) text_out_valid <= 0;

            // The system registers answer when they can. Everything else has 256 clocks.
            waited <= access && !system ? waited+1'b1 : 8'd0;
            if (&waited) faulted <= 1;

            if (access && in_memory) begin
                ready <= 1;
                from_memory <= 1;
            end
            if (wb_cyc && block_ack) begin
                ready <= 1;
                from_memory <= 0;
                read_data <= block_data;
            end
            if (system && !exited && !leaving && !(send && text_out_valid)) begin
                ready <= 1;
                from_memory <= 0;
                case (register)
                    0: read_data <= CLOCK_HZ;
                    1: read_data <= have_key ? {24'd0,key} : 32'h80000000;
                    2: read_data <= now[31:0];
                    3: read_data <= now_high;
                    4: read_data <= timer;
                    5: read_data <= {15'd0,enable};
                    6: read_data <= {15'd0,pending};
                    default: read_data <= 0;
                endcase
                if (register==2) now_high <= now[63:32];
                if (register==1 && !writing && have_key) key_out <= key_out+1'b1;
            end
            if (send && !text_out_valid) begin
                text_out <= write_data[7:0];
                text_out_valid <= 1;
            end
            if (writing && register==4) begin
                timer <= write_data;
                timer_set <= 0;
                timer_due <= 0;
            end else if (!timer_set && timer_wait) timer_set <= 1;
            if (writing && register==5) enable <= write_data[16:0];
            if (leaving) begin
                exited <= 1;
                exit_code <= write_data[7:0];
            end
        end
    end
endmodule

// SPDX-License-Identifier: ISC
// ISC License
//
// Copyright (c) 2026 the ice40opt contributors
//
// Permission to use, copy, modify, and/or distribute this software for any
// purpose with or without fee is hereby granted, provided that the above
// copyright notice and this permission notice appear in all copies.
//
// THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
// WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
// MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
// ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
// WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
// ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
// OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
