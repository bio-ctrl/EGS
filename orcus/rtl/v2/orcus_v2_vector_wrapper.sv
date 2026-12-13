// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — unified SRAM-streaming SOFTMAX/RMSNORM adapter.
// Uses Bank-1 read client 2 and write client 1. The descriptor remains stable
// through acceptance; all local address checks are repeated at this boundary.
module orcus_v2_vector_wrapper (
    input  wire         clk,
    input  wire         rst,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [319:0] descriptor,
    output reg          done,
    output reg          error,
    output reg  [15:0]  completed_units,

    output reg  [7:0]   wr_req,
    output reg  [71:0]  wr_addr,
    output reg  [255:0] wr_data,
    input  wire [7:0]   wr_grant,

    output reg  [11:0]  rd_req,
    output reg  [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data,
    input  wire         score_stream_valid,
    output wire         score_stream_ready,
    input  wire [31:0]  score_stream_data,
    input  wire         score_stream_last
);
    localparam [3:0] ST_IDLE       = 4'd0;
    localparam [3:0] ST_SM_SCORE   = 4'd1;
    localparam [3:0] ST_SM_MASK    = 4'd2;
    localparam [3:0] ST_SM_START   = 4'd3;
    localparam [3:0] ST_SM_WAIT    = 4'd4;
    localparam [3:0] ST_SM_WRITE   = 4'd5;
    localparam [3:0] ST_R_X        = 4'd6;
    localparam [3:0] ST_R_GAMMA    = 4'd7;
    localparam [3:0] ST_R_START    = 4'd8;
    localparam [3:0] ST_R_WAIT     = 4'd9;
    localparam [3:0] ST_R_WRITE    = 4'd10;
    localparam [3:0] ST_SM_STREAM  = 4'd11;

    localparam [1:0] CAP_SCORE = 2'd0;
    localparam [1:0] CAP_MASK  = 2'd1;
    localparam [1:0] CAP_X     = 2'd2;
    localparam [1:0] CAP_GAMMA = 2'd3;

    reg [3:0] state;
    reg [15:0] length_q;
    reg softmax_all_valid_q;
    reg [8:0] stream_count_q;
    reg [8:0] score_base_row_q, mask_base_row_q, output_base_row_q;
    reg [8:0] x_base_row_q, gamma_base_row_q, y_base_row_q;
    reg [8:0] read_index;
    reg [5:0] read_words_q;
    reg [5:0] write_index;
    reg [5:0] write_words_q;
    reg [8:0] capture_index;
    reg [1:0] capture_kind;
    reg capture_pending;

    reg [31:0] score_b0 [0:63], score_b1 [0:63], score_b2 [0:63], score_b3 [0:63];
    reg [7:0]  score_wr_ptr;
    reg signed [31:0] max_score_q;
    wire [5:0] sm_ext_addr;
    reg [127:0] sm_ext_data;
    always @(posedge clk) begin
        sm_ext_data <= {score_b3[sm_ext_addr], score_b2[sm_ext_addr], score_b1[sm_ext_addr], score_b0[sm_ext_addr]};
    end
    reg [31:0]   word_we_sr;
    reg [31:0]   gamma_we_sr;
    reg [1023:0] out_sr;
    reg [255:0] mask_q;
    reg [1023:0] x_q, gamma_q;
    integer wi;
    wire [1023:0] softmax_result;
    wire [1023:0] rmsnorm_result;
    wire sm_busy, sm_done, sm_error;
    wire rms_busy, rms_done, rms_error;

    wire sm_start = (state == ST_SM_START) && !capture_pending;
    wire rms_start = (state == ST_R_START) && !capture_pending;
    wire [8:0] sm_key_count = length_q[8:0];
    wire [9:0] rms_length = length_q[9:0];

    orcus_v2_integer_softmax #(.MAX_KEYS(256), .USE_RAM_PORT(1)) softmax_core (
        .clk(clk), .rst(rst), .start(sm_start), .key_count(sm_key_count),
        .scores_packed(8192'd0), .allowed_mask(mask_q),
        .ext_score_addr(sm_ext_addr), .ext_score_data(sm_ext_data), .ext_max_val(max_score_q),
        .probabilities_packed(softmax_result), .busy(sm_busy),
        .done(sm_done), .error(sm_error)
    );

    orcus_v2_integer_rmsnorm #(.MAX_LANES(256)) rmsnorm_core (
        .clk(clk), .rst(rst), .start(rms_start), .length(rms_length),
        .x_packed(x_q), .gamma_packed(gamma_q), .y_packed(rmsnorm_result),
        .busy(rms_busy), .done(rms_done), .error(rms_error)
    );

    wire [63:0] slot0_addr = {2'b00, descriptor[125:64]};
    wire [63:0] slot1_addr = {2'b00, descriptor[189:128]};
    wire [63:0] slot2_addr = {2'b00, descriptor[253:192]};
    wire [63:0] n = {48'd0, descriptor[35:20]};
    wire [63:0] sm_score_bytes = n * 64'd4;
    wire [63:0] sm_mask_bytes = ((n + 64'd31) / 64'd32) * 64'd4;
    wire [63:0] sm_output_bytes = ((n + 64'd7) / 64'd8) * 64'd4;
    wire [63:0] rms_span_bytes = ((n + 64'd7) / 64'd8) * 64'd4;
    wire [63:0] sm_score_end = slot0_addr + sm_score_bytes;
    wire [63:0] sm_mask_end = slot1_addr + sm_mask_bytes;
    wire [63:0] sm_output_end = slot2_addr + sm_output_bytes;
    wire [63:0] rms_x_end = slot0_addr + rms_span_bytes;
    wire [63:0] rms_gamma_end = slot1_addr + rms_span_bytes;
    wire [63:0] rms_y_end = slot2_addr + rms_span_bytes;
    wire [63:0] stream_query_end = slot0_addr + 64'd8;
    wire [63:0] stream_output_end = slot2_addr + sm_output_bytes;
    wire [63:0] stream_control_end = {2'b00, descriptor[317:256]} + 64'd4;
    wire [63:0] stream_k_end = slot1_addr + (n * 64'd8);
    wire [4:0] stream_feature_end = {1'b0,descriptor[43:40]} + {1'b0,descriptor[39:36]} + 5'd1;

    wire header_valid = (descriptor[15:8] == 8'd2) &&
                        (descriptor[63:61] == 3'd0) &&
                        (descriptor[19:16] == 4'd0) &&
                        (descriptor[43:36] == 8'd0) &&
                        (descriptor[127:126] == 2'b00) &&
                        (descriptor[191:190] == 2'b00) &&
                        (descriptor[255:254] == 2'b00) &&
                        (descriptor[319:256] == 64'd0) &&
                        (n >= 1) && (n <= 256);

    wire sm_nonoverlap = ((sm_score_end <= slot1_addr) || (sm_mask_end <= slot0_addr)) &&
                         ((sm_score_end <= slot2_addr) || (sm_output_end <= slot0_addr)) &&
                         ((sm_mask_end <= slot2_addr) || (sm_output_end <= slot1_addr));
    wire rms_nonoverlap = ((rms_x_end <= slot1_addr) || (rms_gamma_end <= slot0_addr)) &&
                          ((rms_x_end <= slot2_addr) || (rms_y_end <= slot0_addr)) &&
                          ((rms_gamma_end <= slot2_addr) || (rms_y_end <= slot1_addr));

    wire sm_implicit_inplace_valid = (descriptor[44] == 1'b1) &&
        (slot1_addr == 64'd0) && (slot2_addr == slot0_addr) &&
        (slot0_addr[1:0] == 0) && (slot2_addr[1:0] == 0) &&
        (slot0_addr >= 64'd2048) && (sm_score_end <= 64'd4096) &&
        (sm_output_end <= 64'd4096);
    wire sm_masked_valid = (descriptor[44] == 1'b0) &&
        (slot0_addr[1:0] == 0) && (slot1_addr[1:0] == 0) && (slot2_addr[1:0] == 0) &&
        (slot0_addr >= 64'd2048) && (slot1_addr >= 64'd2048) && (slot2_addr >= 64'd2048) &&
        (sm_score_end <= 64'd4096) && (sm_mask_end <= 64'd4096) &&
        (sm_output_end <= 64'd4096) && sm_nonoverlap;
    wire sm_descriptor_valid = header_valid && (descriptor[7:0] == 8'h04) &&
        (sm_implicit_inplace_valid || sm_masked_valid);
    wire stream_descriptor_valid =
        (descriptor[7:0] == 8'h0E) && (descriptor[15:8] == 8'd2) &&
        (descriptor[63:61] == 3'd0) && (descriptor[19:16] != 0) &&
        (descriptor[44] == 1'b1) && (stream_feature_end <= 5'd16) &&
        (n >= 1) && (n <= 256) &&
        (slot0_addr[1:0] == 0) && (slot0_addr >= 64'd2048) &&
        (stream_query_end <= 64'd3072) &&
        (slot1_addr >= 64'd4096) && (slot1_addr[2:0] == 0) &&
        (stream_k_end <= 64'd6144) &&
        (slot2_addr[1:0] == 0) && (slot2_addr >= 64'd2048) &&
        (stream_output_end <= 64'd3072) &&
        (descriptor[319:318] == 2'b00) && (descriptor[257:256] == 2'b00) &&
        ({2'b00,descriptor[317:256]} >= 64'd2048) &&
        (stream_control_end <= 64'd3072) &&
        ((stream_query_end <= slot2_addr) || (stream_output_end <= slot0_addr)) &&
        ((stream_query_end <= {2'b00,descriptor[317:256]}) || (stream_control_end <= slot0_addr)) &&
        ((stream_output_end <= {2'b00,descriptor[317:256]}) || (stream_control_end <= slot2_addr));
    wire rms_descriptor_valid = header_valid && (descriptor[7:0] == 8'h05) &&
        (descriptor[44] == 1'b0) &&
        (slot0_addr[1:0] == 0) && (slot1_addr[1:0] == 0) && (slot2_addr[1:0] == 0) &&
        (slot0_addr >= 64'd2048) && (slot1_addr >= 64'd2048) && (slot2_addr >= 64'd2048) &&
        (rms_x_end <= 64'd4096) && (rms_gamma_end <= 64'd4096) &&
        (rms_y_end <= 64'd4096) && rms_nonoverlap;

    assign cmd_ready = (state == ST_IDLE);
    assign score_stream_ready = (state == ST_SM_STREAM);

    always @* begin
        rd_req = 12'd0;
        rd_addr = 108'd0;
        if ((state == ST_SM_SCORE) || (state == ST_SM_MASK) ||
            (state == ST_R_X) || (state == ST_R_GAMMA)) begin
            rd_req[5] = 1'b1;
            case (state)
                ST_SM_SCORE: rd_addr[45 +: 9] = score_base_row_q + read_index;
                ST_SM_MASK:  rd_addr[45 +: 9] = mask_base_row_q + read_index;
                ST_R_X:      rd_addr[45 +: 9] = x_base_row_q + read_index;
                ST_R_GAMMA:  rd_addr[45 +: 9] = gamma_base_row_q + read_index;
                default: ;
            endcase
        end

        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if (state == ST_SM_WRITE) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = output_base_row_q + write_index;
            wr_data[96 +: 32] = out_sr[31:0];
        end else if (state == ST_R_WRITE) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = y_base_row_q + write_index;
            wr_data[96 +: 32] = out_sr[31:0];
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= ST_IDLE;
            length_q <= 0;
            softmax_all_valid_q <= 1'b0;
            stream_count_q <= 0;
            score_base_row_q <= 0;
            mask_base_row_q <= 0;
            output_base_row_q <= 0;
            x_base_row_q <= 0;
            gamma_base_row_q <= 0;
            y_base_row_q <= 0;
            read_index <= 0;
            read_words_q <= 0;
            write_index <= 0;
            write_words_q <= 0;
            capture_index <= 0;
            capture_kind <= CAP_SCORE;
            capture_pending <= 0;
            score_wr_ptr <= 8'd0; max_score_q <= -32'sd2147483647 - 32'sd1;
            word_we_sr <= 32'd1;
            gamma_we_sr <= 32'd1;
            out_sr <= 0;
            mask_q <= 0;
            x_q <= 0;
            gamma_q <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            done <= 0;
            error <= 0;

            // One-cycle synchronous SRAM read return. A new request may be
            // granted on the same edge that the previous word is captured.
            if (capture_pending) begin
                case (capture_kind)
                    CAP_SCORE: begin
                        case (score_wr_ptr[1:0])
                            2'd0: score_b0[score_wr_ptr[7:2]] <= rd_client_data[160 +: 32];
                            2'd1: score_b1[score_wr_ptr[7:2]] <= rd_client_data[160 +: 32];
                            2'd2: score_b2[score_wr_ptr[7:2]] <= rd_client_data[160 +: 32];
                            2'd3: score_b3[score_wr_ptr[7:2]] <= rd_client_data[160 +: 32];
                        endcase
                        if ((softmax_all_valid_q || mask_q[score_wr_ptr]) && ($signed(rd_client_data[160 +: 32]) > max_score_q))
                            max_score_q <= $signed(rd_client_data[160 +: 32]);
                        score_wr_ptr <= score_wr_ptr + 8'd1;
                    end
                    CAP_MASK: begin
                        for (wi = 0; wi < 32; wi = wi + 1)
                            if (word_we_sr[wi]) mask_q[wi*32 +: 32] <= rd_client_data[160 +: 32];
                        word_we_sr <= {word_we_sr[30:0], 1'b0};
                    end
                    CAP_X: begin
                        for (wi = 0; wi < 32; wi = wi + 1)
                            if (word_we_sr[wi]) x_q[wi*32 +: 32] <= rd_client_data[160 +: 32];
                        word_we_sr <= {word_we_sr[30:0], 1'b0};
                    end
                    CAP_GAMMA: begin
                        for (wi = 0; wi < 32; wi = wi + 1)
                            if (gamma_we_sr[wi]) gamma_q[wi*32 +: 32] <= rd_client_data[160 +: 32];
                        gamma_we_sr <= {gamma_we_sr[30:0], 1'b0};
                    end
                    default: ;
                endcase
                capture_pending <= 0;
            end

            if (rd_req[5] && rd_grant[5]) begin
                capture_pending <= 1;
                capture_index <= read_index;
                case (state)
                    ST_SM_SCORE: capture_kind <= CAP_SCORE;
                    ST_SM_MASK:  capture_kind <= CAP_MASK;
                    ST_R_X:      capture_kind <= CAP_X;
                    ST_R_GAMMA:  capture_kind <= CAP_GAMMA;
                    default: ;
                endcase
            end

            case (state)
                ST_IDLE: begin
                    if (cmd_valid) begin
                        completed_units <= 0;
                        if (stream_descriptor_valid) begin
                            length_q <= descriptor[35:20];
                            output_base_row_q <= (slot2_addr - 64'd2048) >> 2;
                            write_index <= 0;
                            write_words_q <= (descriptor[35:20] + 7) >> 3;
                            score_wr_ptr <= 8'd0; max_score_q <= -32'sd2147483647 - 32'sd1;
                            mask_q <= {256{1'b1}};
                            softmax_all_valid_q <= 1'b1;
                            stream_count_q <= 0;
                            capture_pending <= 0;
                            state <= ST_SM_STREAM;
                        end else if (sm_descriptor_valid) begin
                            length_q <= descriptor[35:20];
                            score_base_row_q <= (slot0_addr - 64'd2048) >> 2;
                            mask_base_row_q <= (slot1_addr - 64'd2048) >> 2;
                            output_base_row_q <= (slot2_addr - 64'd2048) >> 2;
                            read_index <= 0;
                            read_words_q <= (descriptor[35:20] + 31) >> 5;
                            write_index <= 0;
                            write_words_q <= (descriptor[35:20] + 7) >> 3;
                            score_wr_ptr <= 8'd0; max_score_q <= -32'sd2147483647 - 32'sd1;
                            word_we_sr <= 32'd1;
            gamma_we_sr <= 32'd1;
                            mask_q <= descriptor[44] ? {256{1'b1}} : 256'd0;
                            softmax_all_valid_q <= descriptor[44];
                            capture_pending <= 0;
                            state <= descriptor[44] ? ST_SM_SCORE : ST_SM_MASK;
                        end else if (rms_descriptor_valid) begin
                            length_q <= descriptor[35:20];
                            x_base_row_q <= (slot0_addr - 64'd2048) >> 2;
                            gamma_base_row_q <= (slot1_addr - 64'd2048) >> 2;
                            y_base_row_q <= (slot2_addr - 64'd2048) >> 2;
                            read_index <= 0;
                            read_words_q <= (descriptor[35:20] + 7) >> 3;
                            write_index <= 0;
                            write_words_q <= (descriptor[35:20] + 7) >> 3;
                            x_q <= 0;
                            gamma_q <= 0;
                            word_we_sr <= 32'd1;
            gamma_we_sr <= 32'd1;
                            capture_pending <= 0;
                            state <= ST_R_X;
                        end else begin
                            error <= 1;
                        end
                    end
                end

                ST_SM_STREAM: begin
                    if (score_stream_valid && score_stream_ready) begin
                        case (score_wr_ptr[1:0])
                            2'd0: score_b0[score_wr_ptr[7:2]] <= score_stream_data;
                            2'd1: score_b1[score_wr_ptr[7:2]] <= score_stream_data;
                            2'd2: score_b2[score_wr_ptr[7:2]] <= score_stream_data;
                            2'd3: score_b3[score_wr_ptr[7:2]] <= score_stream_data;
                        endcase
                        if ($signed(score_stream_data) > max_score_q)
                            max_score_q <= $signed(score_stream_data);
                        score_wr_ptr <= score_wr_ptr + 8'd1;
                        if (score_stream_last) begin
                            if (stream_count_q + 1'b1 != length_q) begin
                                error <= 1'b1;
                                state <= ST_IDLE;
                            end else begin
                                state <= ST_SM_START;
                            end
                        end else if (stream_count_q + 1'b1 >= length_q) begin
                            error <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            stream_count_q <= stream_count_q + 1'b1;
                        end
                    end
                end

                ST_SM_MASK: begin
                    if (rd_grant[5]) begin
                        if (read_index == read_words_q - 1'b1) begin
                            read_index <= 0;
                            state <= ST_SM_SCORE;
                        end else begin
                            read_index <= read_index + 1'b1;
                        end
                    end
                end

                ST_SM_SCORE: begin
                    if (rd_grant[5]) begin
                        if (read_index == length_q - 1'b1) begin
                            read_index <= 0;
                            state <= ST_SM_START;
                        end else begin
                            read_index <= read_index + 1'b1;
                        end
                    end
                end

                ST_SM_START: if (!capture_pending) state <= ST_SM_WAIT;

                ST_SM_WAIT: begin
                    if (sm_done) begin
                        if (sm_error) begin
                            error <= 1;
                            state <= ST_IDLE;
                        end else begin
                            write_index <= 0;
                            out_sr <= softmax_result;
                            state <= ST_SM_WRITE;
                        end
                    end
                end

                ST_SM_WRITE: begin
                    if (wr_grant[3]) begin
                        if (write_index == write_words_q - 1'b1) begin
                            completed_units <= length_q;
                            done <= 1;
                            state <= ST_IDLE;
                        end else begin
                            write_index <= write_index + 1'b1;
                            out_sr <= (out_sr >> 32);
                        end
                    end
                end

                ST_R_X: begin
                    if (rd_grant[5]) begin
                        if (read_index == read_words_q - 1'b1) begin
                            read_index <= 0;
                            gamma_we_sr <= 32'd1;
                            state <= ST_R_GAMMA;
                        end else begin
                            read_index <= read_index + 1'b1;
                        end
                    end
                end

                ST_R_GAMMA: begin
                    if (rd_grant[5]) begin
                        if (read_index == read_words_q - 1'b1) begin
                            state <= ST_R_START;
                        end else begin
                            read_index <= read_index + 1'b1;
                        end
                    end
                end

                ST_R_START: if (!capture_pending) state <= ST_R_WAIT;

                ST_R_WAIT: begin
                    if (rms_done) begin
                        if (rms_error) begin
                            error <= 1;
                            state <= ST_IDLE;
                        end else begin
                            write_index <= 0;
                            out_sr <= rmsnorm_result;
                            state <= ST_R_WRITE;
                        end
                    end
                end

                ST_R_WRITE: begin
                    if (wr_grant[3]) begin
                        if (write_index == write_words_q - 1'b1) begin
                            completed_units <= length_q;
                            done <= 1;
                            state <= ST_IDLE;
                        end else begin
                            write_index <= write_index + 1'b1;
                            out_sr <= (out_sr >> 32);
                        end
                    end
                end

                default: begin
                    error <= 1;
                    state <= ST_IDLE;
                end
            endcase
        end
    end
endmodule
