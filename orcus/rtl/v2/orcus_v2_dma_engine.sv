// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — platform-neutral 32-bit DMA master and local SRAM adapter.
// One read burst and one write burst may be outstanding independently. The
// sequencer serializes descriptors, so this adapter executes one command at a time.
module orcus_v2_dma_engine (
    input  wire         clk,
    input  wire         rst,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [319:0] descriptor,
    output reg          done,
    output reg          error,
    output reg  [15:0]  completed_units,

    output reg          ar_valid,
    input  wire         ar_ready,
    output reg  [61:0]  ar_addr,
    output reg  [4:0]   ar_burst_words,
    input  wire         r_valid,
    output wire         r_ready,
    input  wire [31:0]  r_data,
    input  wire         r_last,
    input  wire         r_error,

    output reg          aw_valid,
    input  wire         aw_ready,
    output reg  [61:0]  aw_addr,
    output reg  [4:0]   aw_burst_words,
    output reg          w_valid,
    input  wire         w_ready,
    output reg  [31:0]  w_data,
    output reg          w_last,
    input  wire         b_valid,
    output wire         b_ready,
    input  wire         b_error,

    output reg  [7:0]   wr_req,
    output reg  [71:0]  wr_addr,
    output reg  [255:0] wr_data,
    input  wire [7:0]   wr_grant,
    output reg  [11:0]  rd_req,
    output reg  [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data
);
    localparam [3:0] S_IDLE       = 4'd0;
    localparam [3:0] S_READ_ADDR  = 4'd1;
    localparam [3:0] S_READ_DATA  = 4'd2;
    localparam [3:0] S_WRITE_ADDR = 4'd3;
    localparam [3:0] S_LOCAL_REQ  = 4'd4;
    localparam [3:0] S_LOCAL_WAIT = 4'd5;
    localparam [3:0] S_WRITE_DATA = 4'd6;
    localparam [3:0] S_WRITE_RESP = 4'd7;
    localparam [3:0] S_READ_DRAIN = 4'd8;

    reg [3:0] state;
    reg [7:0] opcode_q;
    reg [61:0] external_addr_q;
    reg [10:0] local_word_q;
    reg [15:0] remaining_q;
    reg [4:0] burst_words_q;
    reg [4:0] burst_remaining_q;
    reg [31:0] write_data_q;
    wire [62:0] slot0_end = {1'b0,descriptor[125:64]} + ({47'd0,descriptor[35:20]} << 2);
    wire [62:0] slot1_end = {1'b0,descriptor[189:128]} + ({47'd0,descriptor[35:20]} << 2);

    wire [1:0] local_bank = local_word_q[10:9];
    wire local_write_granted = wr_grant[local_bank*2 + 1];
    wire local_read_granted = rd_grant[local_bank*3 + 2];

    function [4:0] choose_burst;
        input [61:0] address;
        input [15:0] words_left;
        reg [10:0] words_to_boundary;
        reg [10:0] candidate;
        reg [4:0] words_to_beat_boundary;
        begin
            // Address is word aligned. A 4-KiB page contains 1,024 words.
            // The F2 PCIM bridge issues one aligned 512-bit (16-word) beat
            // per ORCUS sub-burst, so also stop at each 64-byte beat boundary.
            words_to_boundary = 11'd1024 - {1'b0,address[11:2]};
            words_to_beat_boundary = 5'd16 - {1'b0,address[5:2]};
            candidate = words_left;
            if (candidate > 11'd16) candidate = 11'd16;
            if (candidate > words_to_boundary)
                candidate = words_to_boundary;
            if (candidate > {6'd0,words_to_beat_boundary})
                candidate = {6'd0,words_to_beat_boundary};
            choose_burst = candidate[4:0];
        end
    endfunction

    assign cmd_ready = (state == S_IDLE);
    assign r_ready = (state == S_READ_DRAIN) ||
                     ((state == S_READ_DATA) && r_valid &&
                      (r_error || (r_last != (burst_remaining_q == 5'd1)) ||
                       local_write_granted));
    assign b_ready = (state == S_WRITE_RESP);

    always @* begin
        ar_valid = (state == S_READ_ADDR);
        ar_addr = external_addr_q;
        ar_burst_words = burst_words_q;

        aw_valid = (state == S_WRITE_ADDR);
        aw_addr = external_addr_q;
        aw_burst_words = burst_words_q;

        w_valid = (state == S_WRITE_DATA);
        w_data = write_data_q;
        w_last = (burst_remaining_q == 5'd1);

        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if ((state == S_READ_DATA) && r_valid && !r_error &&
            (r_last == (burst_remaining_q == 5'd1))) begin
            wr_req[local_bank*2 + 1] = 1'b1;
            wr_addr[(local_bank*18 + 9) +: 9] = local_word_q[8:0];
            wr_data[(local_bank*2 + 1)*32 +: 32] = r_data;
        end

        rd_req = 12'd0;
        rd_addr = 108'd0;
        if (state == S_LOCAL_REQ) begin
            rd_req[local_bank*3 + 2] = 1'b1;
            rd_addr[(local_bank*27 + 18) +: 9] = local_word_q[8:0];
        end
    end

    task fail_command;
        begin
            error <= 1'b1;
            state <= S_IDLE;
        end
    endtask

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            opcode_q <= 0;
            external_addr_q <= 0;
            local_word_q <= 0;
            remaining_q <= 0;
            burst_words_q <= 0;
            burst_remaining_q <= 0;
            write_data_q <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                S_IDLE: begin
                    if (cmd_valid) begin
                        opcode_q <= descriptor[7:0];
                        remaining_q <= descriptor[35:20];
                        completed_units <= 0;
                        if ((descriptor[7:0] == 8'h01) || (descriptor[7:0] == 8'h0C)) begin
                            // WEIGHT_LOAD -> Bank 0; INPUT_TOKEN_LOAD -> Bank 1.
                            external_addr_q <= descriptor[125:64];
                            local_word_q <= descriptor[189:128] >> 2;
                            if ((descriptor[127:126] != 2'b01) ||
                                (descriptor[191:190] != 2'b00) ||
                                (descriptor[129:128] != 0) ||
                                ((descriptor[7:0] == 8'h01) && ((descriptor[189:128] >= 576) || (slot1_end > 63'd576))) ||
                                ((descriptor[7:0] == 8'h0C) && ((descriptor[189:128] < 2048) || (slot1_end > 63'd4096))) ||
                                (slot0_end > 63'h4000000000000000) ||
                                (descriptor[35:20] == 0) ||
                                ((descriptor[7:0] == 8'h01) && (descriptor[35:20] > 144)) ||
                                ((descriptor[7:0] == 8'h0C) && (descriptor[35:20] > 512))) begin
                                fail_command();
                            end else begin
                                burst_words_q <= choose_burst(
                                    descriptor[125:64], descriptor[35:20]);
                                state <= S_READ_ADDR;
                            end
                        end else if (descriptor[7:0] == 8'h08) begin
                            // OUTPUT_WRITEBACK: local Bank 1 slot 0 -> external slot 1.
                            external_addr_q <= descriptor[189:128];
                            local_word_q <= descriptor[125:64] >> 2;
                            if ((descriptor[191:190] != 2'b01) ||
                                (descriptor[127:126] != 2'b00) ||
                                (descriptor[65:64] != 0) ||
                                (descriptor[125:64] < 2048) ||
                                (slot0_end > 63'd4096) ||
                                (descriptor[129:128] != 0) ||
                                (slot1_end > 63'h4000000000000000) ||
                                (descriptor[35:20] == 0) ||
                                (descriptor[35:20] > 256)) begin
                                fail_command();
                            end else begin
                                burst_words_q <= choose_burst(
                                    descriptor[189:128], descriptor[35:20]);
                                state <= S_WRITE_ADDR;
                            end
                        end else begin
                            fail_command();
                        end
                    end
                end

                S_READ_ADDR: begin
                    if (ar_valid && ar_ready) begin
                        burst_remaining_q <= burst_words_q;
                        state <= S_READ_DATA;
                    end
                end

                S_READ_DATA: begin
                    if (r_valid && r_ready) begin
                        if (r_error || (r_last != (burst_remaining_q == 5'd1))) begin
                            if (r_last) fail_command();
                            else state <= S_READ_DRAIN;
                        end else begin
                            completed_units <= completed_units + 1'b1;
                            external_addr_q <= external_addr_q + 62'd4;
                            local_word_q <= local_word_q + 1'b1;
                            remaining_q <= remaining_q - 1'b1;
                            burst_remaining_q <= burst_remaining_q - 1'b1;
                            if (burst_remaining_q == 5'd1) begin
                                if (remaining_q == 16'd1) begin
                                    done <= 1'b1;
                                    state <= S_IDLE;
                                end else begin
                                    burst_words_q <= choose_burst(
                                        external_addr_q + 62'd4,
                                        remaining_q - 1'b1);
                                    state <= S_READ_ADDR;
                                end
                            end
                        end
                    end
                end

                S_READ_DRAIN: begin
                    // Once AR has been accepted, consume the rest of the R burst
                    // after an error/protocol mismatch before releasing the engine.
                    if (r_valid && r_ready && r_last)
                        fail_command();
                end

                S_WRITE_ADDR: begin
                    if (aw_valid && aw_ready) begin
                        burst_remaining_q <= burst_words_q;
                        state <= S_LOCAL_REQ;
                    end
                end

                S_LOCAL_REQ: begin
                    if (local_read_granted)
                        state <= S_LOCAL_WAIT;
                end

                S_LOCAL_WAIT: begin
                    // SRAM reads are synchronous; data is visible one cycle
                    // after the grant edge.
                    write_data_q <= rd_client_data[(local_bank*3 + 2)*32 +: 32];
                    state <= S_WRITE_DATA;
                end

                S_WRITE_DATA: begin
                    if (w_valid && w_ready) begin
                        local_word_q <= local_word_q + 1'b1;
                        burst_remaining_q <= burst_remaining_q - 1'b1;
                        if (burst_remaining_q == 5'd1)
                            state <= S_WRITE_RESP;
                        else
                            state <= S_LOCAL_REQ;
                    end
                end

                S_WRITE_RESP: begin
                    if (b_valid && b_ready) begin
                        if (b_error) begin
                            fail_command();
                        end else begin
                            completed_units <= completed_units + burst_words_q;
                            remaining_q <= remaining_q - burst_words_q;
                            external_addr_q <= external_addr_q +
                                               ({57'd0,burst_words_q} << 2);
                            if (remaining_q == burst_words_q) begin
                                done <= 1'b1;
                                state <= S_IDLE;
                            end else begin
                                burst_words_q <= choose_burst(
                                    external_addr_q + ({57'd0,burst_words_q} << 2),
                                    remaining_q - burst_words_q);
                                state <= S_WRITE_ADDR;
                            end
                        end
                    end
                end

                default: fail_command();
            endcase
        end
    end
endmodule
