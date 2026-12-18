// LogicRook live logic analyzer. One clock, 1 to 32 probes, triggers set over a UART.
// All probes must be synchronous to clk. CLKS_PER_BIT is 8 to 65535. DEPTH_LOG2 is 8 to 12.
//
// Frames in both directions: A5 5A, type, length (2), payload, CRC-16/CCITT-FALSE (2) over
// type, length and payload. Multi-byte values are little-endian.
//   to device:  01 identify, 02 configure, 03 arm, 04 stop, 05 trigger now, 06 status
//   configure:  samples before the trigger (2), then 4 trigger bits per probe, probe 0 first:
//               0 ignore, 1 low, 2 high, 3 rising, 4 falling, 5 either edge
//   to host:    81 version, width, log2 depth, clock period in ps (4), probe map hash (8)
//               82 to 86 state, error
//               90 samples before the trigger (2), forced, then the samples, oldest first
//   states:     0 idle, 1 armed, 2 triggered, 3 sending
//   errors:     1 bad length, 2 bad value or not configured, 3 busy
// Damaged frames are dropped silently. Commands are ignored while a capture is being sent.
//
// hold delays the next frame. busy is high while one is sent. Where the line is not shared, hold is 0.
module ff_live_scope #(
    parameter integer WIDTH=8,
    parameter integer DEPTH_LOG2=10,
    parameter integer CLKS_PER_BIT=104,
    parameter [31:0] PERIOD_PS=83333,
    parameter [63:0] MAP_HASH=64'd0
)(
    input wire clk,
    input wire rx,
    input wire [WIDTH-1:0] probes,
    output wire tx,
    input wire hold,
    output wire busy
);
    localparam IDLE=0, ARMED=1, TRIGGERED=2, SENDING=3;
    localparam integer LANES=(WIDTH+7)/8;
    localparam [7:0] WIDTH_BYTE=WIDTH, DEPTH_BYTE=DEPTH_LOG2, LANE_COUNT=LANES;
    localparam [15:0] BIT_TIME=CLKS_PER_BIT-1, HALF_BIT=CLKS_PER_BIT/2-1;
    localparam [15:0] CAPTURE_BYTES=3+(1<<DEPTH_LOG2)*LANES;

    function [15:0] crc_byte(input [15:0] crc, input [7:0] data);
        reg [7:0] x;
        begin
            x = crc[15:8]^data;
            x = x^(x>>4);
            crc_byte = {crc[7:0],8'd0}^{x[3:0],12'd0}^{3'd0,x,5'd0}^{8'd0,x};
        end
    endfunction

    // Registers start at zero on power-up, which holds the core in reset for 16 clocks.
    reg [3:0] started=0;
    wire rst=~&started;
    always @(posedge clk) if (rst) started <= started+1'b1;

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

    // ---- frame parser. A configuration is written in place and is void until its CRC passes.
    reg [1:0] state;
    reg [2:0] field;
    reg [7:0] kind, size, at;
    reg [15:0] rx_crc;
    reg bad_value, writable, configured, command;
    reg [15:0] pre;
    reg [WIDTH*4-1:0] codes;
    wire configuring = kind==2;
    integer n;
    always @(posedge clk) begin
        command <= 0;
        if (rst) begin
            field <= 0;
            configured <= 0;
        end else if (quiet) field <= 0;
        else if (rx_valid) begin
            if (field>=2 && field<=5) rx_crc <= crc_byte(rx_crc,rx_data);
            case (field)
                0: if (rx_data==8'ha5) field <= 1;
                1: begin
                    rx_crc <= 16'hffff;
                    if (rx_data==8'h5a) field <= 2;
                    else if (rx_data!=8'ha5) field <= 0;
                end
                2: begin
                    kind <= rx_data;
                    at <= 0;
                    bad_value <= 0;
                    field <= 3;
                end
                3: begin
                    size <= rx_data;
                    field <= 4;
                    writable <= configuring && state==IDLE && rx_data==18;
                end
                4: begin
                    // No command is longer than 255 bytes, so this was not a frame.
                    field <= rx_data!=0 ? 0 : size!=0 ? 5 : 6;
                    if (rx_data==0 && writable) configured <= 0;
                end
                5: begin
                    at <= at+1'b1;
                    if (at+1'b1==size) field <= 6;
                    if (writable) begin
                        if (at==0) pre[7:0] <= rx_data;
                        else if (at==1) begin
                            pre[15:8] <= rx_data;
                            if ({rx_data,pre[7:0]}>>DEPTH_LOG2 != 0) bad_value <= 1;
                        end else begin
                            for (n=0;n<WIDTH;n=n+1)
                                if (n/2==at-2) codes[4*n +: 4] <= (n%2)!=0 ? rx_data[7:4] : rx_data[3:0];
                            if (rx_data[3:0]>5 || rx_data[7:4]>5) bad_value <= 1;
                        end
                    end
                end
                6: begin
                    field <= rx_data==rx_crc[7:0] ? 7 : 0;
                end
                7: begin
                    field <= 0;
                    if (rx_data==rx_crc[15:8]) begin
                        command <= 1;
                        if (writable && !bad_value) configured <= 1;
                    end
                end
            endcase
        end
    end

    // ---- capture. The sample in `older` is stored in the same clock that its match is known.
    reg [WIDTH-1:0] newer, older;
    reg [WIDTH-1:0] good;
    reg match, has_edge;
    integer b;
    always @* for (b=0;b<WIDTH;b=b+1) case (codes[4*b +: 4])
        1: good[b]=!newer[b];
        2: good[b]=newer[b];
        3: good[b]=newer[b] && !older[b];
        4: good[b]=!newer[b] && older[b];
        5: good[b]=newer[b]!=older[b];
        default: good[b]=1'b1;
    endcase
    reg [WIDTH-1:0] edge_codes;
    always @* for (b=0;b<WIDTH;b=b+1) edge_codes[b]=codes[4*b +: 4]>=3;
    always @(posedge clk) begin
        newer <= probes;
        older <= newer;
        match <= &good;
        has_edge <= |edge_codes;
    end

    reg [WIDTH-1:0] samples [0:(1<<DEPTH_LOG2)-1];
    reg [DEPTH_LOG2-1:0] wr, rd, stored, after;
    reg first, force_now, forced, capture_done;
    wire storing = state==ARMED || state==TRIGGERED;
    wire eligible = stored==pre[DEPTH_LOG2-1:0];
    wire natural = match && !(first && has_edge);
    wire fire = state==ARMED && eligible && (natural || force_now);
    reg [WIDTH-1:0] sample;
    always @(posedge clk) if (storing) samples[wr] <= older;
    always @(posedge clk) sample <= samples[rd];

    // ---- command execution and replies
    reg reply, reply_identity;
    reg [2:0] reply_kind;
    reg [1:0] reply_state, reply_error;
    wire known = kind>=1 && kind<=6;
    wire bad_length = configuring ? size!=18 : size!=0;
    wire reply_taken, next_sample;
    always @(posedge clk) begin
        if (rst) begin
            state <= IDLE;
            reply <= 0;
            force_now <= 0;
            rd <= 0;
        end else begin
            if (reply_taken) reply <= 0;
            if (storing) begin
                wr <= wr+1'b1;
                first <= 0;
                if (!eligible) stored <= stored+1'b1;
            end
            if (fire) begin
                forced <= !natural;
                after <= ~pre[DEPTH_LOG2-1:0];
                state <= (&pre[DEPTH_LOG2-1:0]) ? SENDING : TRIGGERED;
            end else if (state==TRIGGERED) begin
                after <= after-1'b1;
                if (after==1) state <= SENDING;
            end
            if (storing) rd <= wr+1'b1;
            else if (next_sample) rd <= rd+1'b1;
            if (capture_done) state <= IDLE;

            if (command && known && state!=SENDING && !(fire && (&pre[DEPTH_LOG2-1:0])) &&
                !(state==TRIGGERED && after==1)) begin
                reply <= 1;
                reply_identity <= kind==1 && !bad_length;
                reply_kind <= kind[2:0];
                reply_error <= 0;
                reply_state <= fire ? TRIGGERED : state;
                if (bad_length) reply_error <= 1;
                else case (kind)
                    // A frame that began during a capture was not stored.
                    2: if (state!=IDLE || !writable) reply_error <= 3;
                       else if (!configured) reply_error <= 2;
                    3: if (state!=IDLE) reply_error <= 3;
                       else if (!configured) reply_error <= 2;
                       else begin
                           state <= ARMED;
                           reply_state <= ARMED;
                           first <= 1;
                           stored <= 0;
                           force_now <= 0;
                           wr <= 0;
                       end
                    4: begin
                        state <= IDLE;
                        reply_state <= IDLE;
                    end
                    5: if (state==ARMED) force_now <= 1;
                    default: ;
                endcase
            end
        end
    end

    // ---- frame transmitter. Replies go before a finished capture.
    reg active, capture;
    reg [2:0] part;
    reg [15:0] index;
    reg [15:0] tx_crc;
    reg [2:0] lane;
    reg identity;
    reg [2:0] sent_kind;
    reg [1:0] sent_state, sent_error;
    reg [15:0] tx_timer;
    reg [3:0] tx_left;
    reg [9:0] tx_shift=10'h3ff;
    assign tx=tx_shift[0];
    assign busy = active || tx_left!=0;
    assign reply_taken = !active && !hold && reply;
    wire ready = active && tx_left==0;
    wire [15:0] length = capture ? CAPTURE_BYTES : identity ? 16'd15 : 16'd2;
    wire [31:0] wide = sample;
    wire in_samples = capture && part==5 && index>=3;
    assign next_sample = ready && in_samples && lane==LANE_COUNT-1;
    reg [7:0] value;
    always @* begin
        value = 8'd0;
        case (part)
            0: value = 8'ha5;
            1: value = 8'h5a;
            2: value = capture ? 8'h90 : {5'b10000,sent_kind};
            3: value = length[7:0];
            4: value = length[15:8];
            5: if (capture) case (index)
                   0: value = pre[7:0];
                   1: value = pre[15:8];
                   2: value = {7'd0,forced};
                   default: value = wide[8*lane[1:0] +: 8];
               endcase else if (identity) case (index[3:0])
                   0: value = 8'd1;
                   1: value = WIDTH_BYTE;
                   2: value = DEPTH_BYTE;
                   3: value = PERIOD_PS[7:0];
                   4: value = PERIOD_PS[15:8];
                   5: value = PERIOD_PS[23:16];
                   6: value = PERIOD_PS[31:24];
                   7: value = MAP_HASH[7:0];
                   8: value = MAP_HASH[15:8];
                   9: value = MAP_HASH[23:16];
                   10: value = MAP_HASH[31:24];
                   11: value = MAP_HASH[39:32];
                   12: value = MAP_HASH[47:40];
                   13: value = MAP_HASH[55:48];
                   default: value = MAP_HASH[63:56];
               endcase else value = index[0] ? {6'd0,sent_error} : {6'd0,sent_state};
            6: value = tx_crc[7:0];
            7: value = tx_crc[15:8];
        endcase
    end
    always @(posedge clk) begin
        capture_done <= 0;
        if (rst) begin
            active <= 0;
            tx_left <= 0;
            tx_shift <= 10'h3ff;
        end else begin
            if (tx_left!=0) begin
                if (tx_timer!=0) tx_timer <= tx_timer-1'b1;
                else begin
                    tx_timer <= BIT_TIME;
                    tx_left <= tx_left-1'b1;
                    tx_shift <= {1'b1,tx_shift[9:1]};
                end
            end
            if (!active) begin
                part <= 0;
                index <= 0;
                lane <= 0;
                tx_crc <= 16'hffff;
                capture <= !reply;
                identity <= reply_identity;
                sent_kind <= reply_kind;
                sent_state <= reply_state;
                sent_error <= reply_error;
                active <= !hold && (reply || (state==SENDING && !capture_done));
            end else if (ready) begin
                tx_shift <= {1'b1,value,1'b0};
                tx_timer <= BIT_TIME;
                tx_left <= 10;
                if (part>=2 && part<=5) tx_crc <= crc_byte(tx_crc,value);
                if (part==5) begin
                    index <= index+1'b1;
                    if (index+1'b1==length) part <= 6;
                end else part <= part+1'b1;
                if (in_samples) lane <= lane==LANE_COUNT-1 ? 0 : lane+1'b1;
                if (part==7) begin
                    active <= 0;
                    capture_done <= capture;
                end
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
