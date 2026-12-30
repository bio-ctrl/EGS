// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 Rev 1.5.2 — autonomous Q·K score engine using atomic Bank-2 K rows.
module orcus_v2_qk_score_engine (
    input  wire         clk,
    input  wire         rst,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [319:0] descriptor,
    output reg          done,
    output reg          error,
    output reg  [15:0]  completed_units,

    output reg  [11:0]  rd_req,
    output reg  [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data,

    output reg  [7:0]   wr_req,
    output reg  [71:0]  wr_addr,
    output reg  [255:0] wr_data,
    input  wire [7:0]   wr_grant,

    output wire         krow_lock_req,
    input  wire         krow_lock_grant,
    output wire         krow_lock_release,
    output wire         krow_req,
    output wire [7:0]   krow_index,
    input  wire         krow_ready,
    input  wire         krow_valid,
    input  wire [63:0]  krow_data,
    input  wire         krow_range_valid,
    output wire         score_stream_valid,
    input  wire         score_stream_ready,
    output wire [31:0]  score_stream_data,
    output wire         score_stream_last,
    input  wire         softmax_done,
    input  wire         softmax_error
);
    localparam [3:0] ST_IDLE         = 4'd0;
    localparam [3:0] ST_QUERY0_REQ   = 4'd1;
    localparam [3:0] ST_QUERY0_CAP   = 4'd2;
    localparam [3:0] ST_QUERY1_REQ   = 4'd3;
    localparam [3:0] ST_QUERY1_CAP   = 4'd4;
    localparam [3:0] ST_CONTROL_REQ  = 4'd5;
    localparam [3:0] ST_CONTROL_CAP  = 4'd6;
    localparam [3:0] ST_LOCK_WAIT    = 4'd7;
    localparam [3:0] ST_STREAM       = 4'd8;
    localparam [3:0] ST_DRAIN        = 4'd9;
    localparam [3:0] ST_RELEASE      = 4'd10;
    localparam [3:0] ST_DONE         = 4'd11;

    reg [3:0] state;
    reg stream_mode_q;
    reg [8:0] key_count_q;
    reg [3:0] feature_offset_q;
    reg [4:0] feature_count_q;
    reg [7:0] score_shift_q;
    reg [8:0] query_base_word_q;
    reg [8:0] control_base_word_q;
    reg [8:0] score_base_word_q;
    reg [7:0] krow_base_index_q;
    reg [8:0] issue_count_q;
    reg [8:0] response_count_q;
    reg [8:0] score_write_count_q;
    reg [63:0] query_q;

    reg [31:0] score_fifo [0:1];
    reg fifo_wr_ptr;
    reg fifo_rd_ptr;
    reg [1:0] fifo_count;

    wire score_pop = (fifo_count != 0) && (stream_mode_q ? score_stream_ready : wr_grant[3]);
    wire [2:0] fifo_count_after = {1'b0,fifo_count} +
                                  (krow_valid ? 3'd1 : 3'd0) -
                                  (score_pop ? 3'd1 : 3'd0);
    wire score_can_issue = (fifo_count_after < 3'd2);

    wire stream_descriptor = (descriptor[7:0] == 8'h0E);
    assign cmd_ready = (state == ST_IDLE);
    assign score_stream_valid = stream_mode_q && (fifo_count != 0);
    assign score_stream_data = score_fifo[fifo_rd_ptr];
    assign score_stream_last = score_stream_valid && (score_write_count_q + 1'b1 == key_count_q);
    assign krow_lock_req = (state == ST_LOCK_WAIT);
    assign krow_lock_release = (state == ST_RELEASE);
    assign krow_req = (state == ST_STREAM) &&
                      (issue_count_q < key_count_q) &&
                      krow_ready && score_can_issue;
    assign krow_index = krow_base_index_q + issue_count_q[7:0];

    function [31:0] qk_scaled_score;
        input [63:0] query;
        input [63:0] key;
        input [3:0] feature_offset;
        input [4:0] feature_count;
        input [7:0] score_shift;
        reg signed [4:0] query_lane;
        reg signed [4:0] key_lane;
        reg signed [9:0] product;
        reg signed [15:0] raw_dot;
        reg signed [31:0] numerator;
        reg signed [31:0] scaled;
        reg [31:0] magnitude;
        reg [31:0] rounded_magnitude;
        integer lane;
        begin
            raw_dot = 16'sd0;
            for (lane = 0; lane < 16; lane = lane + 1) begin
                if (lane < feature_count) begin
                    query_lane = $signed(query[(feature_offset + lane)*4 +: 4]);
                    key_lane = $signed(key[(feature_offset + lane)*4 +: 4]);
                    product = query_lane * key_lane;
                    raw_dot = raw_dot + product;
                end
            end

            numerator = $signed({{16{raw_dot[15]}},raw_dot}) <<< 8;
            magnitude = numerator[31] ? (~numerator + 32'd1) : numerator;
            // Constant divisors preserve the exact Q8 rounding rule while
            // avoiding a run-time variable divider in the score datapath.
            case (feature_count)
                5'd1:  rounded_magnitude=(((magnitude + 32'd128) * 64'd16777216) >> 32);
                5'd2:  rounded_magnitude=(((magnitude + 32'd181) * 64'd11864551) >> 32);
                5'd3:  rounded_magnitude=(((magnitude + 32'd221) * 64'd9695186) >> 32);
                5'd4:  rounded_magnitude=(((magnitude + 32'd256) * 64'd8388608) >> 32);
                5'd5:  rounded_magnitude=(((magnitude + 32'd286) * 64'd7508685) >> 32);
                5'd6:  rounded_magnitude=(((magnitude + 32'd313) * 64'd6850028) >> 32);
                5'd7:  rounded_magnitude=(((magnitude + 32'd338) * 64'd6344118) >> 32);
                5'd8:  rounded_magnitude=(((magnitude + 32'd362) * 64'd5932276) >> 32);
                5'd9:  rounded_magnitude=(((magnitude + 32'd384) * 64'd5592406) >> 32);
                5'd10: rounded_magnitude=(((magnitude + 32'd404) * 64'd5308984) >> 32);
                5'd11: rounded_magnitude=(((magnitude + 32'd424) * 64'd5058855) >> 32);
                5'd12: rounded_magnitude=(((magnitude + 32'd443) * 64'd4847593) >> 32);
                5'd13: rounded_magnitude=(((magnitude + 32'd461) * 64'd4653270) >> 32);
                5'd14: rounded_magnitude=(((magnitude + 32'd478) * 64'd4487950) >> 32);
                5'd15: rounded_magnitude=(((magnitude + 32'd495) * 64'd4333974) >> 32);
                default: rounded_magnitude=(((magnitude + 32'd512) * 64'd4194304) >> 32);
            endcase
            scaled = numerator[31] ? -$signed(rounded_magnitude) :
                                      $signed(rounded_magnitude);

            if (score_shift == 0) begin
                qk_scaled_score = scaled;
            end else begin
                magnitude = scaled[31] ? (~scaled + 32'd1) : scaled;
                rounded_magnitude =
                    (magnitude + (32'd1 << (score_shift - 1))) >> score_shift;
                qk_scaled_score = scaled[31] ? -$signed(rounded_magnitude) :
                                               $signed(rounded_magnitude);
            end
        end
    endfunction

    always @* begin
        rd_req = 12'd0;
        rd_addr = 108'd0;
        if ((state == ST_QUERY0_REQ) || (state == ST_QUERY1_REQ) ||
            (state == ST_CONTROL_REQ)) begin
            rd_req[3] = 1'b1; // Bank-1 legacy read client 0.
            case (state)
                ST_QUERY0_REQ: rd_addr[27 +: 9] = query_base_word_q;
                ST_QUERY1_REQ: rd_addr[27 +: 9] = query_base_word_q + 9'd1;
                default:       rd_addr[27 +: 9] = control_base_word_q;
            endcase
        end

        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if ((fifo_count != 0) && !stream_mode_q) begin
            wr_req[3] = 1'b1; // Bank-1 legacy write client 1.
            wr_addr[27 +: 9] = score_base_word_q + score_write_count_q;
            wr_data[96 +: 32] = score_fifo[fifo_rd_ptr];
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= ST_IDLE;
            stream_mode_q <= 1'b0;
            key_count_q <= 0;
            feature_offset_q <= 0;
            feature_count_q <= 0;
            score_shift_q <= 0;
            query_base_word_q <= 0;
            control_base_word_q <= 0;
            score_base_word_q <= 0;
            krow_base_index_q <= 0;
            issue_count_q <= 0;
            response_count_q <= 0;
            score_write_count_q <= 0;
            query_q <= 0;
            fifo_wr_ptr <= 0;
            fifo_rd_ptr <= 0;
            fifo_count <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            done <= 0;
            error <= 0;

            if (score_pop)
                fifo_rd_ptr <= ~fifo_rd_ptr;
            if (krow_valid) begin
                score_fifo[fifo_wr_ptr] <= qk_scaled_score(
                    query_q, krow_data, feature_offset_q,
                    feature_count_q, score_shift_q);
                fifo_wr_ptr <= ~fifo_wr_ptr;
            end
            case ({krow_valid,score_pop})
                2'b10: fifo_count <= fifo_count + 1'b1;
                2'b01: fifo_count <= fifo_count - 1'b1;
                default: fifo_count <= fifo_count;
            endcase
            if (score_pop) begin
                score_write_count_q <= score_write_count_q + 1'b1;
                completed_units <= score_write_count_q + 1'b1;
            end

            case (state)
                ST_IDLE: begin
                    if (cmd_valid) begin
                        completed_units <= 0;
                        if (((descriptor[7:0] != 8'h02) && (descriptor[7:0] != 8'h0E)) ||
                            (descriptor[15:8] != 8'd2) ||
                            (descriptor[44] != 1'b1) ||
                            (descriptor[63:61] != 3'b000) ||
                            (descriptor[19:16] == 0) ||
                            (descriptor[35:20] == 0) ||
                            (descriptor[35:20] > 256) ||
                            (({1'b0,descriptor[43:40]} +
                              {1'b0,descriptor[39:36]} + 5'd1) > 5'd16) ||
                            (descriptor[127:126] != 2'b00) ||
                            (descriptor[191:190] != 2'b00) ||
                            (descriptor[255:254] != 2'b00) ||
                            (descriptor[319:318] != 2'b00) ||
                            (descriptor[125:64] < 2048) ||
                            (({1'b0,descriptor[125:64]} + 63'd8) > (stream_descriptor ? 63'd3072 : 63'd4096)) ||
                            (descriptor[189:128] < 4096) ||
                            (({1'b0,descriptor[189:128]} +
                              ({47'd0,descriptor[35:20]} << 3)) > 63'd6144) ||
                            (descriptor[130:128] != 3'b000) ||
                            (descriptor[253:192] < 2048) ||
                            (({1'b0,descriptor[253:192]} +
                              (stream_descriptor ? ((({54'd0,descriptor[35:20]} + 63'd7) >> 3) << 2) : ({47'd0,descriptor[35:20]} << 2))) >
                             (stream_descriptor ? 63'd3072 : 63'd4096)) ||
                            (descriptor[317:256] < 2048) ||
                            (({1'b0,descriptor[317:256]} + 63'd4) > (stream_descriptor ? 63'd3072 : 63'd4096))) begin
                            error <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            stream_mode_q <= stream_descriptor;
                            key_count_q <= descriptor[35:20];
                            feature_offset_q <= descriptor[43:40];
                            feature_count_q <= {1'b0,descriptor[39:36]} + 5'd1;
                            query_base_word_q <= descriptor[125:64] >> 2;
                            krow_base_index_q <=
                                (descriptor[189:128] - 62'd4096) >> 3;
                            score_base_word_q <= descriptor[253:192] >> 2;
                            control_base_word_q <= descriptor[317:256] >> 2;
                            issue_count_q <= 0;
                            response_count_q <= 0;
                            score_write_count_q <= 0;
                            fifo_count <= 0;
                            fifo_wr_ptr <= 0;
                            fifo_rd_ptr <= 0;
                            query_q <= 0;
                            state <= ST_QUERY0_REQ;
                        end
                    end
                end

                ST_QUERY0_REQ: begin
                    if (rd_grant[3])
                        state <= ST_QUERY0_CAP;
                end

                ST_QUERY0_CAP: begin
                    query_q[31:0] <= rd_client_data[96 +: 32];
                    state <= ST_QUERY1_REQ;
                end

                ST_QUERY1_REQ: begin
                    if (rd_grant[3])
                        state <= ST_QUERY1_CAP;
                end

                ST_QUERY1_CAP: begin
                    query_q[63:32] <= rd_client_data[96 +: 32];
                    state <= ST_CONTROL_REQ;
                end

                ST_CONTROL_REQ: begin
                    if (rd_grant[3])
                        state <= ST_CONTROL_CAP;
                end

                ST_CONTROL_CAP: begin
                    if ((rd_client_data[103:96] > 8'd30) ||
                        (rd_client_data[127:104] != 24'd0) ||
                        !krow_range_valid) begin
                        error <= 1'b1;
                        state <= ST_IDLE;
                    end else begin
                        score_shift_q <= rd_client_data[103:96];
                        state <= ST_LOCK_WAIT;
                    end
                end

                ST_LOCK_WAIT: begin
                    if (krow_lock_grant) begin
                        issue_count_q <= 0;
                        response_count_q <= 0;
                        score_write_count_q <= 0;
                        fifo_count <= 0;
                        fifo_wr_ptr <= 0;
                        fifo_rd_ptr <= 0;
                        state <= ST_STREAM;
                    end
                end

                ST_STREAM: begin
                    if (stream_mode_q && softmax_error) begin
                        error <= 1'b1;
                        fifo_count <= 0;
                        state <= ST_RELEASE;
                    end else begin
                        if (krow_req && krow_ready)
                            issue_count_q <= issue_count_q + 1'b1;
                        if (krow_valid) begin
                            response_count_q <= response_count_q + 1'b1;
                            if (response_count_q + 1'b1 == key_count_q)
                                state <= ST_DRAIN;
                        end
                    end
                end

                ST_DRAIN: begin
                    if (stream_mode_q && softmax_error) begin
                        error <= 1'b1;
                        fifo_count <= 0;
                        state <= ST_RELEASE;
                    end else if ((fifo_count == 0) && !krow_valid &&
                                 (!stream_mode_q || softmax_done)) begin
                        state <= ST_RELEASE;
                    end
                end

                ST_RELEASE: state <= ST_DONE;

                ST_DONE: begin
                    done <= 1'b1;
                    state <= ST_IDLE;
                end

                default: begin
                    error <= 1'b1;
                    state <= ST_IDLE;
                end
            endcase
        end
    end
endmodule
