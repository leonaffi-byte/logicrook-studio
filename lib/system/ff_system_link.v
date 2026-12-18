// LogicRook system: the board's UART, shared by console text, the program loader and the live analyzer.
// 115200 baud or any CLKS_PER_BIT from 8 to 65535.
//
// Frames in both directions: A5 5A, type, length (2), payload, CRC-16/CCITT-FALSE (2) over
// type, length and payload. Multi-byte values are little-endian. All other bytes are console text.
//   to board:  20 identify, 21 stop, 22 write: address (4), whole words (4 to 128 bytes)
//              23 check: address (4), length (4), 24 run, 25 status
//   to host:   A0 version, state, memory in KB (2), clock in Hz (4), interface hash (8), source hash (8)
//              A1, A4, A5 state, exit code, last bus address (4)
//              A3 CRC-16 of the checked memory (2)
//   states:    0 stopped, 1 running, 2 exited, 3 trap, 4 bus fault
// Write has no reply. Write and check are ignored unless the processor is stopped.
// Damaged and unknown frames are dropped silently.
//
// hold delays the next byte or frame. busy is high while one is sent, and drops between text bytes
// so that the analyzer gets its turn.
module ff_system_link #(
    parameter integer CLKS_PER_BIT=104,
    parameter integer MEMORY_KB=8,
    parameter [31:0] CLOCK_HZ=32'd12000000
)(
    input wire clk,
    input wire rst,
    input wire rx,
    input wire hold,
    output wire tx,
    output wire busy,
    // Identity: what programs rely on, and all hardware sources.
    input wire [63:0] interface_hash,
    input wire [63:0] source_hash,
    // processor control and memory. The memory answers one clock after the address.
    output reg stop,
    output reg mem_write,
    output reg [15:2] mem_addr,
    output reg [31:0] mem_wdata,
    input wire [31:0] mem_rdata,
    input wire exited,
    input wire trapped,
    input wire faulted,
    input wire [7:0] exit_code,
    input wire [31:0] cpu_addr,
    // console
    input wire [7:0] text_out,
    input wire text_out_valid,
    output wire text_out_ready,
    output reg [7:0] text_in,
    output reg text_in_valid
);
    localparam [15:0] BIT_TIME=CLKS_PER_BIT-1, HALF_BIT=CLKS_PER_BIT/2-1, MEMORY=MEMORY_KB;
    localparam [7:0] IDENTIFY=8'h20, STOP=8'h21, WRITE=8'h22, CHECK=8'h23, RUN=8'h24, STATUS=8'h25;

    function [15:0] crc_byte(input [15:0] crc, input [7:0] data);
        reg [7:0] x;
        begin
            x = crc[15:8]^data;
            x = x^(x>>4);
            crc_byte = {crc[7:0],8'd0}^{x[3:0],12'd0}^{3'd0,x,5'd0}^{8'd0,x};
        end
    endfunction

    // ---- UART receiver
    reg [1:0] rx_sync;
    wire rx_bit=rx_sync[1];
    reg [15:0] rx_timer;
    reg [3:0] rx_left;
    reg rx_wait_high;
    reg [7:0] rx_data;
    reg rx_valid;
    always @(posedge clk) begin
        rx_sync <= {rx_sync[0],rx};
        rx_valid <= 0;
        if (rst) begin
            rx_sync <= 2'b11;
            rx_left <= 0;
            rx_wait_high <= 0;
        end else if (rx_wait_high) begin
            if (rx_bit) rx_wait_high <= 0;
        end else if (rx_left==0) begin
            if (!rx_bit) begin
                rx_left <= 10;
                rx_timer <= HALF_BIT;
            end
        end else if (rx_timer!=0) rx_timer <= rx_timer-1'b1;
        else begin
            rx_timer <= BIT_TIME;
            rx_left <= rx_left-1'b1;
            if (rx_left==10) begin
                if (rx_bit) rx_left <= 0;
            end else if (rx_left==1) begin
                rx_valid <= rx_bit;
                rx_wait_high <= !rx_bit;
            end else rx_data <= {rx_bit,rx_data[7:1]};
        end
    end

    // ---- silence of 4096 bit times ends an unfinished frame
    reg [15:0] quiet_timer;
    reg [11:0] quiet_bits;
    reg quiet;
    always @(posedge clk) begin
        quiet <= 0;
        if (rst || rx_valid) begin
            quiet_timer <= BIT_TIME;
            quiet_bits <= 0;
        end else if (quiet_timer!=0) quiet_timer <= quiet_timer-1'b1;
        else begin
            quiet_timer <= BIT_TIME;
            quiet_bits <= quiet_bits+1'b1;
            quiet <= &quiet_bits;
        end
    end

    // ---- frame parser. Written words go to the memory as they arrive. The host checks them afterwards.
    reg [2:0] field;
    reg [7:0] kind, size, at;
    reg [15:0] rx_crc;
    reg [31:0] address, data;
    reg command, text_late;
    reg [7:0] late;
    always @(posedge clk) begin
        command <= 0;
        text_in_valid <= text_late;
        text_in <= late;
        text_late <= 0;
        if (rst) begin
            field <= 0;
            text_in_valid <= 0;
        end else if (quiet) begin
            field <= 0;
            if (field==1) begin
                text_in <= 8'ha5;
                text_in_valid <= 1;
            end
        end else if (rx_valid) begin
            if (field>=2 && field<=5) rx_crc <= crc_byte(rx_crc,rx_data);
            case (field)
                0: if (rx_data==8'ha5) field <= 1;
                else begin
                    text_in <= rx_data;
                    text_in_valid <= 1;
                end
                1: begin
                    rx_crc <= 16'hffff;
                    if (rx_data==8'h5a) field <= 2;
                    else begin
                        // The byte before this one was text after all.
                        text_in <= 8'ha5;
                        text_in_valid <= 1;
                        if (rx_data!=8'ha5) begin
                            field <= 0;
                            late <= rx_data;
                            text_late <= 1;
                        end
                    end
                end
                2: begin
                    kind <= rx_data;
                    at <= 0;
                    field <= 3;
                end
                3: begin
                    size <= rx_data;
                    field <= 4;
                end
                // No command is longer than 255 bytes, so this was not a frame.
                4: field <= rx_data!=0 ? 0 : size!=0 ? 5 : 6;
                5: begin
                    at <= at+1'b1;
                    if (at+1'b1==size) field <= 6;
                    if (at<4) address <= {rx_data,address[31:8]};
                    else data <= {rx_data,data[31:8]};
                end
                6: field <= rx_data==rx_crc[7:0] ? 7 : 0;
                7: begin
                    field <= 0;
                    command <= rx_data==rx_crc[15:8];
                end
            endcase
        end
    end

    // ---- commands and the memory
    reg word_ready;
    reg [15:2] write_at;
    reg checking, check_load, check_wait;
    reg [1:0] lane;
    reg [16:0] left;
    reg [15:0] sum;
    reg [31:0] word;
    reg reply;
    reg [2:0] reply_kind;
    wire reply_taken;
    wire bad_length = size!=(kind==CHECK ? 8 : 0);
    always @(posedge clk) begin
        mem_write <= 0;
        word_ready <= rx_valid && field==5 && kind==WRITE && at>=4 && at[1:0]==3;
        if (rst) begin
            stop <= 0;
            reply <= 0;
            checking <= 0;
            word_ready <= 0;
        end else begin
            if (reply_taken) reply <= 0;
            if (rx_valid && field==5 && at==3) write_at <= {address[23:16],address[15:10]};
            if (word_ready && stop && !checking) begin
                mem_write <= 1;
                mem_addr <= write_at;
                mem_wdata <= data;
                write_at <= write_at+1'b1;
            end
            if (checking) begin
                if (check_wait) begin
                    check_wait <= 0;
                    check_load <= 1;
                end else if (check_load) begin
                    check_load <= 0;
                    word <= mem_rdata;
                    mem_addr <= mem_addr+1'b1;
                end else if (left==0) begin
                    checking <= 0;
                    reply <= 1;
                    reply_kind <= CHECK[2:0];
                end else begin
                    sum <= crc_byte(sum,word[7:0]);
                    word <= {8'd0,word[31:8]};
                    left <= left-1'b1;
                    lane <= lane+1'b1;
                    check_load <= lane==3;
                end
            end
            if (command && !bad_length) case (kind)
                IDENTIFY, STATUS: begin
                    reply <= 1;
                    reply_kind <= kind[2:0];
                end
                STOP, RUN: begin
                    stop <= kind==STOP;
                    checking <= 0;
                    reply <= 1;
                    reply_kind <= kind[2:0];
                end
                CHECK: if (stop) begin
                    checking <= 1;
                    check_wait <= 1;
                    check_load <= 0;
                    mem_addr <= address[15:2];
                    left <= data[16:0];
                    lane <= 0;
                    sum <= 16'hffff;
                end
                default: ;
            endcase
        end
    end

    // ---- transmitter. A reply goes before text. One clock without busy separates two items.
    reg active, gap;
    reg [2:0] part;
    reg [4:0] index;
    reg [2:0] sent_kind;
    reg [15:0] tx_crc;
    reg [15:0] tx_timer;
    reg [3:0] tx_left;
    reg [9:0] tx_shift=10'h3ff;
    assign tx=tx_shift[0];
    wire free = !active && tx_left==0 && !gap && !hold;
    wire start = free && (reply || text_out_valid);
    assign busy = active || tx_left!=0 || start;
    assign reply_taken = free && reply;
    assign text_out_ready = free && !reply && text_out_valid;
    wire ready = active && tx_left==0;
    wire identity = sent_kind==IDENTIFY[2:0], checked = sent_kind==CHECK[2:0];
    wire [4:0] length = identity ? 5'd24 : checked ? 5'd2 : 5'd6;
    wire [2:0] state = stop ? 3'd0 : exited ? 3'd2 : trapped ? 3'd3 : faulted ? 3'd4 : 3'd1;
    reg [47:0] status;
    wire [191:0] about = {source_hash,interface_hash,CLOCK_HZ,MEMORY,5'd0,status[2:0],8'd1};
    reg [7:0] value;
    always @* case (part)
        0: value = 8'ha5;
        1: value = 8'h5a;
        2: value = {5'b10100,sent_kind};
        3: value = {3'd0,length};
        4: value = 8'd0;
        5: value = identity ? about[8*index +: 8] : checked ? sum[8*index[0] +: 8] : status[8*index[2:0] +: 8];
        6: value = tx_crc[7:0];
        default: value = tx_crc[15:8];
    endcase
    always @(posedge clk) begin
        if (rst) begin
            active <= 0;
            gap <= 0;
            tx_left <= 0;
            tx_shift <= 10'h3ff;
        end else begin
            gap <= busy;
            if (tx_left!=0) begin
                if (tx_timer!=0) tx_timer <= tx_timer-1'b1;
                else begin
                    tx_timer <= BIT_TIME;
                    tx_left <= tx_left-1'b1;
                    tx_shift <= {1'b1,tx_shift[9:1]};
                end
            end
            if (reply_taken) begin
                active <= 1;
                part <= 0;
                index <= 0;
                tx_crc <= 16'hffff;
                sent_kind <= reply_kind;
                // The address stays on the bus when the processor has stopped on its own.
                status <= {trapped || faulted ? cpu_addr : 32'd0,exited ? exit_code : 8'd0,5'd0,state};
                if (stop) status[47:8] <= 0;
            end else if (text_out_ready) begin
                tx_shift <= {1'b1,text_out,1'b0};
                tx_timer <= BIT_TIME;
                tx_left <= 10;
            end else if (ready) begin
                tx_shift <= {1'b1,value,1'b0};
                tx_timer <= BIT_TIME;
                tx_left <= 10;
                if (part>=2 && part<=5) tx_crc <= crc_byte(tx_crc,value);
                if (part==5) begin
                    index <= index+1'b1;
                    if (index+1'b1==length) part <= 6;
                end else part <= part+1'b1;
                if (part==7) active <= 0;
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
