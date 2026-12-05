// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — bounded integer vector arithmetic cores.
// Softmax advances all 256 exponent recurrences in parallel (112 cycles max),
// normalizes eight keys per cycle, and performs deterministic largest-remainder
// awards. RMSNorm reduces all lanes in parallel and normalizes eight per cycle.
module orcus_v2_integer_softmax #(
    parameter MAX_KEYS = 256
) (
    input wire clk, input wire rst, input wire start,
    input wire [8:0] key_count,
    input wire [MAX_KEYS*32-1:0] scores_packed,
    input wire [MAX_KEYS-1:0] allowed_mask,
    output reg [MAX_KEYS*4-1:0] probabilities_packed,
    output wire busy, output reg done, output reg error
);
    localparam S_IDLE=3'd0, S_EXP_ITER=3'd1, S_TOTAL=3'd2,
               S_NORMALIZE=3'd3, S_AWARD_SCAN=3'd4,
               S_AWARD_COMMIT=3'd5, S_FINISH=3'd6;
    reg [2:0] state;
    reg [8:0] key_count_q, exp_cycle, norm_index;
    reg signed [31:0] score_mem [0:MAX_KEYS-1];
    reg [31:0] exp_work [0:MAX_KEYS-1];
    reg [31:0] exp_mem [0:MAX_KEYS-1];
    reg [31:0] remainder_mem [0:MAX_KEYS-1];
    reg [3:0] probability_mem [0:MAX_KEYS-1];
    reg [6:0] steps_left [0:MAX_KEYS-1];
    reg [MAX_KEYS-1:0] mask_mem, awarded;
    reg [31:0] total_exp, floor_sum;
    reg [3:0] missing;
    reg [8:0] best_index;

    integer i, allowed_count, max_tmp, group_sum_tmp;
    reg signed [32:0] diff_tmp;
    reg [31:0] exp_next_tmp, total_tmp, product_tmp, quotient_tmp, remainder_tmp;

    reg best_found;
    reg [8:0] best_index_comb;
    reg [31:0] best_remainder_comb;
    integer scan_i;

    assign busy = (state != S_IDLE);

    always @* begin
        best_found = 1'b0;
        best_index_comb = 0;
        best_remainder_comb = 0;
        for (scan_i=0; scan_i<MAX_KEYS; scan_i=scan_i+1) begin
            if ((scan_i < key_count_q) && mask_mem[scan_i] && !awarded[scan_i]) begin
                if (!best_found || (remainder_mem[scan_i] > best_remainder_comb)) begin
                    best_found = 1'b1;
                    best_index_comb = scan_i;
                    best_remainder_comb = remainder_mem[scan_i];
                end
            end
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            done <= 0;
            error <= 0;
            probabilities_packed <= 0;
            key_count_q <= 0;
            exp_cycle <= 0;
            norm_index <= 0;
            total_exp <= 0;
            floor_sum <= 0;
            missing <= 0;
            best_index <= 0;
            mask_mem <= 0;
            awarded <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                S_IDLE: if (start) begin
                    allowed_count = 0;
                    max_tmp = -2147483647 - 1;
                    if (key_count == 0 || key_count > MAX_KEYS) begin
                        error <= 1;
                        done <= 1;
                    end else begin
                        for (i=0; i<MAX_KEYS; i=i+1) begin
                            score_mem[i] <= $signed(scores_packed[i*32 +: 32]);
                            mask_mem[i] <= (i < key_count) ? allowed_mask[i] : 1'b0;
                            exp_work[i] <= 0;
                            exp_mem[i] <= 0;
                            remainder_mem[i] <= 0;
                            probability_mem[i] <= 0;
                            steps_left[i] <= 0;
                            awarded[i] <= 0;
                            if ((i < key_count) && allowed_mask[i]) begin
                                allowed_count = allowed_count + 1;
                                if ($signed(scores_packed[i*32 +: 32]) > max_tmp)
                                    max_tmp = $signed(scores_packed[i*32 +: 32]);
                            end
                        end
                        probabilities_packed <= 0;
                        if (allowed_count == 0) begin
                            error <= 1;
                            done <= 1;
                        end else begin
                            key_count_q <= key_count;
                            for (i=0; i<MAX_KEYS; i=i+1) begin
                                if ((i < key_count) && allowed_mask[i]) begin
                                    diff_tmp = $signed(max_tmp) -
                                               $signed(scores_packed[i*32 +: 32]);
                                    if (diff_tmp >= 33'sd8) begin
                                        exp_work[i] <= 0;
                                        exp_mem[i] <= 0;
                                        steps_left[i] <= 0;
                                    end else begin
                                        exp_work[i] <= 32'd4096;
                                        exp_mem[i] <= 32'd4096;
                                        steps_left[i] <= diff_tmp[6:0] << 4;
                                    end
                                end
                            end
                            exp_cycle <= 0;
                            state <= S_EXP_ITER;
                        end
                    end
                end

                S_EXP_ITER: begin
                    for (i=0; i<MAX_KEYS; i=i+1) begin
                        if ((i < key_count_q) && (steps_left[i] != 0)) begin
                            exp_next_tmp = (exp_work[i] * 32'd3856 + 32'd2048) >> 12;
                            exp_work[i] <= exp_next_tmp;
                            steps_left[i] <= steps_left[i] - 1'b1;
                            if (steps_left[i] == 1)
                                exp_mem[i] <= exp_next_tmp;
                        end
                    end
                    if (exp_cycle == 9'd111) begin
                        state <= S_TOTAL;
                    end else begin
                        exp_cycle <= exp_cycle + 1'b1;
                    end
                end

                S_TOTAL: begin
                    total_tmp = 0;
                    for (i=0; i<MAX_KEYS; i=i+1)
                        if (i < key_count_q)
                            total_tmp = total_tmp + exp_mem[i];
                    if (total_tmp == 0) begin
                        error <= 1;
                        done <= 1;
                        state <= S_IDLE;
                    end else begin
                        total_exp <= total_tmp;
                        floor_sum <= 0;
                        norm_index <= 0;
                        state <= S_NORMALIZE;
                    end
                end

                S_NORMALIZE: begin
                    group_sum_tmp = 0;
                    for (i=0; i<8; i=i+1) begin
                        if ((norm_index + i) < key_count_q) begin
                            product_tmp = exp_mem[norm_index+i] * 32'd7;
                            quotient_tmp = product_tmp / total_exp;
                            remainder_tmp = product_tmp % total_exp;
                            probability_mem[norm_index+i] <= quotient_tmp[3:0];
                            remainder_mem[norm_index+i] <= remainder_tmp;
                            group_sum_tmp = group_sum_tmp + quotient_tmp;
                        end
                    end
                    floor_sum <= floor_sum + group_sum_tmp;
                    if ((norm_index + 9'd8) >= key_count_q) begin
                        if ((floor_sum + group_sum_tmp) == 7) begin
                            state <= S_FINISH;
                        end else begin
                            missing <= 7 - (floor_sum + group_sum_tmp);
                            state <= S_AWARD_SCAN;
                        end
                    end else begin
                        norm_index <= norm_index + 9'd8;
                    end
                end

                S_AWARD_SCAN: begin
                    if (!best_found) begin
                        error <= 1;
                        done <= 1;
                        state <= S_IDLE;
                    end else begin
                        best_index <= best_index_comb;
                        state <= S_AWARD_COMMIT;
                    end
                end

                S_AWARD_COMMIT: begin
                    probability_mem[best_index] <= probability_mem[best_index] + 1'b1;
                    awarded[best_index] <= 1'b1;
                    if (missing == 1) begin
                        missing <= 0;
                        state <= S_FINISH;
                    end else begin
                        missing <= missing - 1'b1;
                        state <= S_AWARD_SCAN;
                    end
                end

                S_FINISH: begin
                    for (i=0; i<MAX_KEYS; i=i+1)
                        probabilities_packed[i*4 +: 4] <= probability_mem[i];
                    done <= 1;
                    state <= S_IDLE;
                end

                default: begin
                    state <= S_IDLE;
                    error <= 1;
                    done <= 1;
                end
            endcase
        end
    end
endmodule


module orcus_v2_integer_rmsnorm #(
    parameter MAX_LANES = 256
) (
    input wire clk, input wire rst, input wire start,
    input wire [9:0] length,
    input wire [MAX_LANES*4-1:0] x_packed,
    input wire [MAX_LANES*4-1:0] gamma_packed,
    output reg [MAX_LANES*4-1:0] y_packed,
    output wire busy, output reg done, output reg error
);
    localparam R_IDLE=2'd0, R_NORMALIZE=2'd1, R_FINISH=2'd2;
    reg [1:0] state;
    reg [MAX_LANES*4-1:0] x_q, gamma_q;
    reg [9:0] length_q, index;
    reg [15:0] denom_q8;

    integer i, sum_tmp;
    reg signed [4:0] x_tmp, gamma_tmp;
    reg [4:0] abs_x_tmp;
    reg [31:0] scaled_tmp;
    reg [15:0] denom_tmp;

    integer lane_x, lane_gamma, numerator_tmp, abs_num_tmp;
    integer quotient_tmp, remainder_tmp, result_tmp;

    function [15:0] isqrt32;
        input [31:0] value;
        reg [31:0] op, root, rem, trial;
        integer j;
        begin
            op = value; root = 0; rem = 0;
            for (j=0; j<16; j=j+1) begin
                rem = (rem << 2) | (op >> 30);
                op = op << 2;
                root = root << 1;
                trial = (root << 1) | 1;
                if (rem >= trial) begin
                    rem = rem - trial;
                    root = root + 1;
                end
            end
            isqrt32 = root[15:0];
        end
    endfunction

    function [3:0] rms_lane;
        input signed [3:0] x_value;
        input signed [3:0] gamma_value;
        input [15:0] denominator;
        integer numerator, magnitude, quotient, remainder, result;
        begin
            numerator = x_value * gamma_value * 1024;
            magnitude = numerator < 0 ? -numerator : numerator;
            quotient = magnitude / denominator;
            remainder = magnitude % denominator;
            if (2 * remainder >= denominator)
                quotient = quotient + 1;
            result = numerator < 0 ? -quotient : quotient;
            if (result > 7) result = 7;
            if (result < -8) result = -8;
            rms_lane = result[3:0];
        end
    endfunction

    assign busy = (state != R_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= R_IDLE;
            done <= 0;
            error <= 0;
            y_packed <= 0;
            x_q <= 0;
            gamma_q <= 0;
            length_q <= 0;
            index <= 0;
            denom_q8 <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                R_IDLE: if (start) begin
                    if (length == 0 || length > MAX_LANES) begin
                        error <= 1;
                        done <= 1;
                    end else begin
                        x_q <= x_packed;
                        gamma_q <= gamma_packed;
                        y_packed <= 0;
                        length_q <= length;
                        index <= 0;
                        sum_tmp = 0;
                        for (i=0; i<MAX_LANES; i=i+1) begin
                            if (i < length) begin
                                x_tmp = $signed(x_packed[i*4 +: 4]);
                                abs_x_tmp = (x_tmp < 0) ? -x_tmp : x_tmp;
                                sum_tmp = sum_tmp + abs_x_tmp * abs_x_tmp;
                            end
                        end
                        if (sum_tmp == 0) begin
                            denom_q8 <= 0;
                            state <= R_FINISH;
                        end else begin
                            scaled_tmp = (sum_tmp << 16) / length;
                            denom_tmp = isqrt32(scaled_tmp);
                            denom_q8 <= denom_tmp;
                            if (denom_tmp == 0)
                                state <= R_FINISH;
                            else
                                state <= R_NORMALIZE;
                        end
                    end
                end

                R_NORMALIZE: begin
                    for (i=0; i<8; i=i+1) begin
                        if ((index + i) < length_q) begin
                            lane_x = $signed(x_q[(index+i)*4 +: 4]);
                            lane_gamma = $signed(gamma_q[(index+i)*4 +: 4]);
                            y_packed[(index+i)*4 +: 4] <= rms_lane(lane_x, lane_gamma, denom_q8);
                        end
                    end
                    if ((index + 10'd8) >= length_q)
                        state <= R_FINISH;
                    else
                        index <= index + 10'd8;
                end

                R_FINISH: begin
                    done <= 1;
                    state <= R_IDLE;
                end

                default: begin
                    state <= R_IDLE;
                    error <= 1;
                    done <= 1;
                end
            endcase
        end
    end
endmodule
