// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS M11.5.2 — Rev 1.5 post-processing execution engine.
// Implements REQUANTIZE_INT4 (0x09), RESIDUAL_ADD_INT4 (0x0A),
// and ATTENTION_CONTEXT_MIX (0x0B). Bank-1 accesses use read client 2
// and write client 1. V-cache data remains on the internal 64-bit Bank-3 path.
module orcus_v2_postprocess_engine (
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

    output wire         vrow_lock_req,
    input  wire         vrow_lock_grant,
    output wire         vrow_lock_release,
    output wire         vrow_req,
    output wire [7:0]   vrow_index,
    input  wire         vrow_ready,
    input  wire         vrow_valid,
    input  wire [63:0]  vrow_data,
    input  wire         vrow_range_valid
);
    localparam [4:0] ST_IDLE             = 5'd0;
    localparam [4:0] ST_PARAM_REQ        = 5'd1;
    localparam [4:0] ST_PARAM_CAP        = 5'd2;
    localparam [4:0] ST_PARAM_CHECK      = 5'd3;
    localparam [4:0] ST_ACC_REQ          = 5'd4;
    localparam [4:0] ST_ACC_CAP          = 5'd5;
    localparam [4:0] ST_REQUANT_WRITE    = 5'd6;
    localparam [4:0] ST_RES_LEFT_REQ     = 5'd7;
    localparam [4:0] ST_RES_LEFT_CAP     = 5'd8;
    localparam [4:0] ST_RES_RIGHT_REQ    = 5'd9;
    localparam [4:0] ST_RES_RIGHT_CAP    = 5'd10;
    localparam [4:0] ST_RES_WRITE        = 5'd11;
    localparam [4:0] ST_PROB_REQ         = 5'd12;
    localparam [4:0] ST_PROB_CAP         = 5'd13;
    localparam [4:0] ST_PROB_CHECK       = 5'd14;
    localparam [4:0] ST_VROW_LOCK_WAIT   = 5'd15;
    localparam [4:0] ST_VROW_STREAM      = 5'd16;
    localparam [4:0] ST_VROW_RELEASE     = 5'd17;
    localparam [4:0] ST_CONTEXT_FINALIZE = 5'd18;
    localparam [4:0] ST_CONTEXT_WRITE    = 5'd19;
    localparam [4:0] ST_CONTEXT_OLD_REQ = 5'd20;
    localparam [4:0] ST_CONTEXT_OLD_CAP = 5'd21;
    localparam [4:0] ST_ASM_SRC_REQ = 5'd22;
    localparam [4:0] ST_ASM_SRC_CAP = 5'd23;
    localparam [4:0] ST_ASM_DST_REQ = 5'd24;
    localparam [4:0] ST_ASM_DST_CAP = 5'd25;
    localparam [4:0] ST_ASM_WRITE = 5'd26;

    reg [4:0] state;
    reg [7:0] opcode_q;
    reg [15:0] length_q;
    reg [7:0] accumulator_format_q;
    reg [4:0] feature_count_q;
    reg [8:0] source0_base_q, source1_base_q, source2_base_q;
    reg [7:0] vrow_base_q;
    reg [3:0] context_feature_offset_q;
    reg [31:0] context_old_word_q;
    reg [31:0] context_merged_word_q;
    reg [3:0] asm_source_offset_q, asm_destination_offset_q;
    reg [4:0] asm_feature_index_q;
    reg [3:0] asm_nibble_q;
    reg [8:0] accumulator_index_q;
    reg [8:0] accumulator_issue_index_q;
    reg [8:0] accumulator_capture_index_q;
    reg accumulator_capture_pending;
    reg [8:0] word_index_q;
    reg [8:0] parameter_index_q;
    reg [8:0] probability_word_index_q;
    reg [8:0] probability_words_q;
    reg [8:0] vrow_issue_count_q;
    reg [8:0] vrow_response_count_q;
    reg [8:0] output_words_q;
    reg [127:0] quantization_record_q;
    reg [31:0] left_word_q;
    reg [31:0] output_word_q;
    reg [63:0] context_output_q;
    reg [2:0] probabilities [0:255];
    reg [11:0] probability_sum_q;
    reg probability_error_q;
    reg signed [15:0] context_accumulator [0:15];

    integer lane;
    integer feature;
    reg [31:0] probability_word;
    reg [3:0] probability_nibble;
    reg [11:0] probability_sum_work;
    reg [31:0] output_word_work;
    reg [3:0] left_nibble, right_nibble;
    reg signed [4:0] residual_sum_work;
    reg [63:0] context_output_work;

    wire [15:0] accumulator_group_end =
        (((word_index_q + 1'b1) << 3) > length_q) ?
        length_q : ((word_index_q + 1'b1) << 3);

    assign cmd_ready = (state == ST_IDLE);
    assign vrow_lock_req = (state == ST_VROW_LOCK_WAIT);
    assign vrow_lock_release = (state == ST_VROW_RELEASE);
    assign vrow_req = (state == ST_VROW_STREAM) &&
                      (vrow_issue_count_q < length_q);
    assign vrow_index = vrow_base_q + vrow_issue_count_q[7:0];

    function [3:0] requantize_lane;
        input signed [31:0] accumulator;
        input [63:0] multiplier;
        input [7:0] shift;
        input [7:0] activation;
        reg signed [95:0] accumulator_ext;
        reg signed [95:0] multiplier_ext;
        reg signed [95:0] product;
        reg [95:0] magnitude;
        reg [95:0] quotient;
        reg [95:0] remainder_mask;
        reg [95:0] half_value;
        reg signed [95:0] rounded_value;
        begin
            accumulator_ext = {{64{accumulator[31]}}, accumulator};
            multiplier_ext = {32'd0, multiplier};
            product = accumulator_ext * multiplier_ext;
            magnitude = product[95] ? (~product + 96'd1) : product;
            quotient = magnitude;
            if (shift != 0) begin
                quotient = magnitude >> shift;
                remainder_mask = (96'd1 << shift) - 96'd1;
                half_value = 96'd1 << (shift - 1'b1);
                if ((magnitude & remainder_mask) >= half_value)
                    quotient = quotient + 96'd1;
            end
            rounded_value = product[95] ? -$signed(quotient) : $signed(quotient);
            if ((activation == 8'd1) && (rounded_value < 0))
                rounded_value = 0;
            if (rounded_value > 7)
                requantize_lane = 4'h7;
            else if (rounded_value < -8)
                requantize_lane = 4'h8;
            else
                requantize_lane = rounded_value[3:0];
        end
    endfunction

    function signed [7:0] multiply_int4_probability;
        input [3:0] value_nibble;
        input [2:0] probability;
        reg signed [3:0] signed_value;
        reg signed [3:0] signed_probability;
        reg signed [7:0] value_extended;
        reg signed [7:0] probability_extended;
        begin
            signed_value = value_nibble;
            signed_probability = {1'b0, probability};
            value_extended = {{4{signed_value[3]}},signed_value};
            probability_extended = {{4{signed_probability[3]}},signed_probability};
            multiply_int4_probability = value_extended * probability_extended;
        end
    endfunction

    function [3:0] quantize_context_lane;
        input signed [15:0] accumulator;
        reg [16:0] magnitude;
        reg [16:0] quotient;
        reg [16:0] remainder;
        reg signed [17:0] rounded_value;
        begin
            magnitude = accumulator[15] ?
                        -$signed({accumulator[15],accumulator}) : {1'b0,accumulator};
            quotient = magnitude / 17'd7;
            remainder = magnitude % 17'd7;
            if ((remainder * 2) >= 7)
                quotient = quotient + 17'd1;
            rounded_value = accumulator[15] ?
                            -$signed({1'b0,quotient}) :
                             $signed({1'b0,quotient});
            if (rounded_value > 7)
                quantize_context_lane = 4'h7;
            else if (rounded_value < -8)
                quantize_context_lane = 4'h8;
            else
                quantize_context_lane = rounded_value[3:0];
        end
    endfunction

    always @* begin
        rd_req = 12'd0;
        rd_addr = 108'd0;
        if ((state == ST_PARAM_REQ) || (state == ST_RES_LEFT_REQ) ||
            (state == ST_RES_RIGHT_REQ) || (state == ST_PROB_REQ) ||
            ((state == ST_ACC_REQ) && (accumulator_issue_index_q < accumulator_group_end)) ||
            (state == ST_CONTEXT_OLD_REQ) || (state == ST_ASM_SRC_REQ) || (state == ST_ASM_DST_REQ)) begin
            rd_req[5] = 1'b1;
            case (state)
                ST_PARAM_REQ:     rd_addr[45 +: 9] = source1_base_q + parameter_index_q;
                ST_ACC_REQ:       rd_addr[45 +: 9] = source0_base_q + accumulator_issue_index_q;
                ST_RES_LEFT_REQ:  rd_addr[45 +: 9] = source0_base_q + word_index_q;
                ST_RES_RIGHT_REQ: rd_addr[45 +: 9] = source1_base_q + word_index_q;
                ST_PROB_REQ:      rd_addr[45 +: 9] = source0_base_q + probability_word_index_q;
                ST_CONTEXT_OLD_REQ: rd_addr[45 +: 9] = source2_base_q + word_index_q;
                ST_ASM_SRC_REQ: rd_addr[45 +: 9] = source0_base_q + ((asm_source_offset_q + asm_feature_index_q) >> 3);
                ST_ASM_DST_REQ: rd_addr[45 +: 9] = source2_base_q + ((asm_destination_offset_q + asm_feature_index_q) >> 3);
                default: ;
            endcase
        end

        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if ((state == ST_REQUANT_WRITE) || (state == ST_RES_WRITE)) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = source2_base_q + word_index_q;
            wr_data[96 +: 32] = output_word_q;
        end else if ((state == ST_CONTEXT_WRITE) || (state == ST_ASM_WRITE)) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = (state == ST_ASM_WRITE) ?
                (source2_base_q + ((asm_destination_offset_q + asm_feature_index_q) >> 3)) :
                (source2_base_q + word_index_q);
            wr_data[96 +: 32] = context_merged_word_q;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= ST_IDLE;
            opcode_q <= 0;
            length_q <= 0;
            accumulator_format_q <= 0;
            feature_count_q <= 0;
            source0_base_q <= 0;
            source1_base_q <= 0;
            source2_base_q <= 0;
            vrow_base_q <= 0;
            accumulator_index_q <= 0;
            accumulator_issue_index_q <= 0;
            accumulator_capture_index_q <= 0;
            accumulator_capture_pending <= 0;
            word_index_q <= 0;
            parameter_index_q <= 0;
            probability_word_index_q <= 0;
            probability_words_q <= 0;
            vrow_issue_count_q <= 0;
            vrow_response_count_q <= 0;
            output_words_q <= 0;
            quantization_record_q <= 0;
            left_word_q <= 0;
            output_word_q <= 0;
            context_output_q <= 0;
            context_feature_offset_q <= 0;
            context_old_word_q <= 0;
            context_merged_word_q <= 0;
            asm_source_offset_q <= 0;
            asm_destination_offset_q <= 0;
            asm_feature_index_q <= 0;
            asm_nibble_q <= 0;
            probability_sum_q <= 0;
            probability_error_q <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
            for (feature = 0; feature < 16; feature = feature + 1)
                context_accumulator[feature] <= 0;
        end else begin
            done <= 0;
            error <= 0;

            case (state)
                ST_IDLE: begin
                    if (cmd_valid) begin
                        opcode_q <= descriptor[7:0];
                        length_q <= descriptor[35:20];
                        source0_base_q <= (descriptor[125:64] - 62'd2048) >> 2;
                        source1_base_q <= (descriptor[189:128] - 62'd2048) >> 2;
                        source2_base_q <= (descriptor[253:192] - 62'd2048) >> 2;
                        if (descriptor[7:0] == 8'h0D)
                            source2_base_q <= (descriptor[189:128] - 62'd2048) >> 2;
                        accumulator_format_q <= descriptor[43:36];
                        feature_count_q <= descriptor[40:36];
                        accumulator_index_q <= 0;
                        accumulator_issue_index_q <= 0;
                        accumulator_capture_index_q <= 0;
                        accumulator_capture_pending <= 0;
                        word_index_q <= 0;
                        parameter_index_q <= 0;
                        probability_word_index_q <= 0;
                        probability_sum_q <= 0;
                        probability_error_q <= 0;
                        vrow_issue_count_q <= 0;
                        vrow_response_count_q <= 0;
                        output_word_q <= 0;
                        completed_units <= 0;
                        for (feature = 0; feature < 16; feature = feature + 1)
                            context_accumulator[feature] <= 0;

                        context_feature_offset_q <= {descriptor[63:61], descriptor[44]};
                        asm_source_offset_q <= descriptor[19:16];
                        asm_destination_offset_q <= descriptor[39:36];
                        asm_feature_index_q <= 0;
                        if (descriptor[7:0] == 8'h09) begin
                            output_words_q <= (descriptor[35:20] + 16'd7) >> 3;
                            state <= ST_PARAM_REQ;
                        end else if (descriptor[7:0] == 8'h0A) begin
                            output_words_q <= (descriptor[35:20] + 16'd7) >> 3;
                            state <= ST_RES_LEFT_REQ;
                        end else if (descriptor[7:0] == 8'h0D) begin
                            state <= ST_ASM_SRC_REQ;
                        end else if (descriptor[7:0] == 8'h0B) begin
                            if (!vrow_range_valid) begin
                                error <= 1'b1;
                                state <= ST_IDLE;
                            end else begin
                                vrow_base_q <= (descriptor[189:128] - 62'd6144) >> 3;
                                feature_count_q <= descriptor[40:36];
                                probability_words_q <= (descriptor[35:20] + 16'd7) >> 3;
                                output_words_q <= (({4'd0,descriptor[63:61],descriptor[44]} + descriptor[43:36] + 8'd7) >> 3);
                                state <= ST_PROB_REQ;
                            end
                        end else begin
                            error <= 1'b1;
                            state <= ST_IDLE;
                        end
                    end
                end

                ST_ASM_SRC_REQ: begin
                    if (rd_grant[5])
                        state <= ST_ASM_SRC_CAP;
                end

                ST_ASM_SRC_CAP: begin
                    asm_nibble_q <= rd_client_data[160 + (((asm_source_offset_q + asm_feature_index_q) & 5'd7) * 4) +: 4];
                    state <= ST_ASM_DST_REQ;
                end

                ST_ASM_DST_REQ: begin
                    if (rd_grant[5])
                        state <= ST_ASM_DST_CAP;
                end

                ST_ASM_DST_CAP: begin
                    context_merged_word_q <= rd_client_data[160 +: 32];
                    context_merged_word_q[((asm_destination_offset_q + asm_feature_index_q) & 5'd7) * 4 +: 4] <= asm_nibble_q;
                    state <= ST_ASM_WRITE;
                end

                ST_ASM_WRITE: begin
                    if (wr_grant[3]) begin
                        completed_units <= asm_feature_index_q + 1'b1;
                        if (asm_feature_index_q + 1'b1 == length_q) begin
                            done <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            asm_feature_index_q <= asm_feature_index_q + 1'b1;
                            state <= ST_ASM_SRC_REQ;
                        end
                    end
                end

                ST_PARAM_REQ: begin
                    if (rd_grant[5])
                        state <= ST_PARAM_CAP;
                end

                ST_PARAM_CAP: begin
                    quantization_record_q[parameter_index_q*32 +: 32] <= rd_client_data[160 +: 32];
                    if (parameter_index_q == 3) begin
                        state <= ST_PARAM_CHECK;
                    end else begin
                        parameter_index_q <= parameter_index_q + 1'b1;
                        state <= ST_PARAM_REQ;
                    end
                end

                ST_PARAM_CHECK: begin
                    if ((quantization_record_q[71:64] > 8'd30) ||
                        (quantization_record_q[79:72] > 8'd1) ||
                        (quantization_record_q[127:80] != 48'd0)) begin
                        error <= 1'b1;
                        state <= ST_IDLE;
                    end else begin
                        accumulator_index_q <= 0;
                        accumulator_issue_index_q <= 0;
                        accumulator_capture_pending <= 0;
                        word_index_q <= 0;
                        output_word_q <= 0;
                        state <= ST_ACC_REQ;
                    end
                end

                ST_ACC_REQ: begin
                    // Pipelined Bank-1 reads: one accumulator request may be
                    // accepted each cycle. The previous synchronous response
                    // is consumed in parallel with the next grant.
                    if (rd_grant[5]) begin
                        accumulator_capture_pending <= 1'b1;
                        accumulator_capture_index_q <= accumulator_issue_index_q;
                        accumulator_issue_index_q <= accumulator_issue_index_q + 1'b1;
                    end else begin
                        accumulator_capture_pending <= 1'b0;
                    end

                    if (accumulator_capture_pending) begin
                        if ((accumulator_format_q == 0) &&
                            (rd_client_data[191:180] != {12{rd_client_data[179]} })) begin
                            error <= 1'b1;
                            accumulator_capture_pending <= 1'b0;
                            state <= ST_IDLE;
                        end else begin
                            output_word_q[accumulator_capture_index_q[2:0]*4 +: 4] <=
                                requantize_lane($signed(rd_client_data[160 +: 32]),
                                                quantization_record_q[63:0],
                                                quantization_record_q[71:64],
                                                quantization_record_q[79:72]);
                            accumulator_index_q <= accumulator_index_q + 1'b1;
                            if (accumulator_index_q + 1'b1 == accumulator_group_end)
                                state <= ST_REQUANT_WRITE;
                        end
                    end
                end

                ST_REQUANT_WRITE: begin
                    if (wr_grant[3]) begin
                        completed_units <= accumulator_index_q;
                        if (accumulator_index_q == length_q) begin
                            done <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            word_index_q <= word_index_q + 1'b1;
                            output_word_q <= 0;
                            state <= ST_ACC_REQ;
                        end
                    end
                end

                ST_RES_LEFT_REQ: begin
                    if (rd_grant[5])
                        state <= ST_RES_LEFT_CAP;
                end

                ST_RES_LEFT_CAP: begin
                    left_word_q <= rd_client_data[160 +: 32];
                    state <= ST_RES_RIGHT_REQ;
                end

                ST_RES_RIGHT_REQ: begin
                    if (rd_grant[5])
                        state <= ST_RES_RIGHT_CAP;
                end

                ST_RES_RIGHT_CAP: begin
                    output_word_work = 32'd0;
                    for (lane = 0; lane < 8; lane = lane + 1) begin
                        if ((word_index_q * 8 + lane) < length_q) begin
                            left_nibble = left_word_q[lane*4 +: 4];
                            right_nibble = rd_client_data[160 + lane*4 +: 4];
                            residual_sum_work = $signed({left_nibble[3],left_nibble}) +
                                                $signed({right_nibble[3],right_nibble});
                            if (residual_sum_work > 7)
                                output_word_work[lane*4 +: 4] = 4'h7;
                            else if (residual_sum_work < -8)
                                output_word_work[lane*4 +: 4] = 4'h8;
                            else
                                output_word_work[lane*4 +: 4] = residual_sum_work[3:0];
                        end
                    end
                    output_word_q <= output_word_work;
                    state <= ST_RES_WRITE;
                end

                ST_RES_WRITE: begin
                    if (wr_grant[3]) begin
                        completed_units <= ((word_index_q + 1'b1) * 8 > length_q) ?
                                           length_q : ((word_index_q + 1'b1) * 8);
                        if (word_index_q + 1'b1 == output_words_q) begin
                            done <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            word_index_q <= word_index_q + 1'b1;
                            state <= ST_RES_LEFT_REQ;
                        end
                    end
                end

                ST_PROB_REQ: begin
                    if (rd_grant[5])
                        state <= ST_PROB_CAP;
                end

                ST_PROB_CAP: begin
                    probability_word = rd_client_data[160 +: 32];
                    probability_sum_work = probability_sum_q;
                    for (lane = 0; lane < 8; lane = lane + 1) begin
                        if ((probability_word_index_q * 8 + lane) < length_q) begin
                            probability_nibble = probability_word[lane*4 +: 4];
                            if (probability_nibble[3]) begin
                                probability_error_q <= 1'b1;
                            end else begin
                                probabilities[probability_word_index_q*8 + lane] <= probability_nibble[2:0];
                                probability_sum_work = probability_sum_work + probability_nibble[2:0];
                            end
                        end
                    end
                    probability_sum_q <= probability_sum_work;
                    if (probability_word_index_q + 1'b1 == probability_words_q) begin
                        state <= ST_PROB_CHECK;
                    end else begin
                        probability_word_index_q <= probability_word_index_q + 1'b1;
                        state <= ST_PROB_REQ;
                    end
                end

                ST_PROB_CHECK: begin
                    if (probability_error_q || (probability_sum_q != 12'd7)) begin
                        error <= 1'b1;
                        state <= ST_IDLE;
                    end else begin
                        state <= ST_VROW_LOCK_WAIT;
                    end
                end

                ST_VROW_LOCK_WAIT: begin
                    if (vrow_lock_grant) begin
                        vrow_issue_count_q <= 0;
                        vrow_response_count_q <= 0;
                        state <= ST_VROW_STREAM;
                    end
                end

                ST_VROW_STREAM: begin
                    if (vrow_req && vrow_ready)
                        vrow_issue_count_q <= vrow_issue_count_q + 1'b1;

                    if (vrow_valid) begin
                        for (feature = 0; feature < 16; feature = feature + 1) begin
                            if (feature < feature_count_q)
                                context_accumulator[feature] <=
                                    context_accumulator[feature] +
                                    $signed(multiply_int4_probability(
                                        vrow_data[(context_feature_offset_q + feature)*4 +: 4],
                                        probabilities[vrow_response_count_q]));
                        end
                        vrow_response_count_q <= vrow_response_count_q + 1'b1;
                        if (vrow_response_count_q + 1'b1 == length_q)
                            state <= ST_VROW_RELEASE;
                    end
                end

                ST_VROW_RELEASE: begin
                    state <= ST_CONTEXT_FINALIZE;
                end

                ST_CONTEXT_FINALIZE: begin
                    context_output_work = 64'd0;
                    for (feature = 0; feature < 16; feature = feature + 1) begin
                        if (feature < feature_count_q)
                            context_output_work[feature*4 +: 4] =
                                quantize_context_lane(context_accumulator[feature]);
                    end
                    context_output_q <= context_output_work;
                    word_index_q <= context_feature_offset_q >> 3;
                    state <= ST_CONTEXT_OLD_REQ;
                end

                ST_CONTEXT_OLD_REQ: begin
                    if (rd_grant[5])
                        state <= ST_CONTEXT_OLD_CAP;
                end

                ST_CONTEXT_OLD_CAP: begin
                    context_old_word_q <= rd_client_data[160 +: 32];
                    context_merged_word_q = rd_client_data[160 +: 32];
                    for (lane = 0; lane < 8; lane = lane + 1) begin
                        if (((word_index_q * 8 + lane) >= context_feature_offset_q) &&
                            ((word_index_q * 8 + lane) < (context_feature_offset_q + feature_count_q)))
                            context_merged_word_q[lane*4 +: 4] =
                                context_output_q[((word_index_q * 8 + lane - context_feature_offset_q) * 4) +: 4];
                    end
                    state <= ST_CONTEXT_WRITE;
                end

                ST_CONTEXT_WRITE: begin
                    if (wr_grant[3]) begin
                        completed_units <= ((word_index_q + 1'b1) * 8 > feature_count_q) ?
                                           feature_count_q : ((word_index_q + 1'b1) * 8);
                        if (word_index_q + 1'b1 == output_words_q) begin
                            done <= 1'b1;
                            state <= ST_IDLE;
                        end else begin
                            word_index_q <= word_index_q + 1'b1;
                            state <= ST_CONTEXT_OLD_REQ;
                        end
                    end
                end

                default: begin
                    error <= 1'b1;
                    state <= ST_IDLE;
                end
            endcase
        end
    end
endmodule
