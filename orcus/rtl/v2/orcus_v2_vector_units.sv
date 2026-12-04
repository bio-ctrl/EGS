// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — bit-exact integer vector Softmax and RMSNorm.
// Arithmetic follows the Python M7/M8 golden contract. Softmax defaults to 256
// keys; RMSNorm defaults to the 10-bit descriptor maximum of 1,023 lanes.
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
    localparam S_IDLE=4'd0, S_EXP_PREP=4'd1, S_EXP_ITER=4'd2,
               S_NORMALIZE=4'd3, S_AWARD_SCAN=4'd4,
               S_AWARD_COMMIT=4'd5, S_FINISH=4'd6;
    reg [3:0] state;
    reg signed [31:0] score_mem [0:MAX_KEYS-1];
    reg [31:0] exp_mem [0:MAX_KEYS-1];
    reg [31:0] remainder_mem [0:MAX_KEYS-1];
    reg [3:0] probability_mem [0:MAX_KEYS-1];
    reg [MAX_KEYS-1:0] mask_mem, awarded;
    reg signed [31:0] max_score;
    reg [8:0] index;
    reg [6:0] steps_left;
    reg [31:0] exp_work, total_exp;
    reg [31:0] floor_sum;
    reg [3:0] missing;
    reg [8:0] best_index;

    integer i, allowed_count, max_tmp, best_tmp;
    reg signed [32:0] diff_tmp;
    reg [31:0] exp_next_tmp, total_tmp, product_tmp, best_rem_tmp;
    reg best_found_tmp;

    assign busy = (state != S_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            done <= 0; error <= 0;
            probabilities_packed <= 0;
            index <= 0; steps_left <= 0;
            exp_work <= 0; total_exp <= 0; floor_sum <= 0;
            missing <= 0; best_index <= 0; max_score <= 0;
            mask_mem <= 0; awarded <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                S_IDLE: if (start) begin
                    allowed_count = 0;
                    max_tmp = -2147483647 - 1;
                    if (key_count == 0 || key_count > MAX_KEYS) begin
                        error <= 1; done <= 1;
                    end else begin
                        for (i=0; i<MAX_KEYS; i=i+1) begin
                            score_mem[i] <= $signed(scores_packed[i*32 +: 32]);
                            exp_mem[i] <= 0;
                            remainder_mem[i] <= 0;
                            probability_mem[i] <= 0;
                            awarded[i] <= 0;
                            if (i < key_count && allowed_mask[i]) begin
                                allowed_count = allowed_count + 1;
                                if ($signed(scores_packed[i*32 +: 32]) > max_tmp)
                                    max_tmp = $signed(scores_packed[i*32 +: 32]);
                            end
                        end
                        mask_mem <= allowed_mask;
                        probabilities_packed <= 0;
                        if (allowed_count == 0) begin
                            error <= 1; done <= 1;
                        end else begin
                            max_score <= max_tmp;
                            index <= 0;
                            state <= S_EXP_PREP;
                        end
                    end
                end

                S_EXP_PREP: begin
                    if (index >= key_count) begin
                        total_tmp = 0;
                        for (i=0; i<MAX_KEYS; i=i+1)
                            total_tmp = total_tmp + exp_mem[i];
                        if (total_tmp == 0) begin
                            error <= 1; state <= S_IDLE; done <= 1;
                        end else begin
                            total_exp <= total_tmp;
                            floor_sum <= 0;
                            index <= 0;
                            state <= S_NORMALIZE;
                        end
                    end else if (!mask_mem[index]) begin
                        exp_mem[index] <= 0;
                        index <= index + 1'b1;
                    end else begin
                        diff_tmp = $signed(max_score) - $signed(score_mem[index]);
                        if (diff_tmp >= 33'sd8) begin
                            exp_mem[index] <= 0;
                            index <= index + 1'b1;
                        end else if (diff_tmp == 0) begin
                            exp_mem[index] <= 32'd4096;
                            index <= index + 1'b1;
                        end else begin
                            exp_work <= 32'd4096;
                            steps_left <= diff_tmp[6:0] << 4;
                            state <= S_EXP_ITER;
                        end
                    end
                end

                S_EXP_ITER: begin
                    exp_next_tmp = (exp_work * 32'd3856 + 32'd2048) >> 12;
                    if (steps_left == 1) begin
                        exp_mem[index] <= exp_next_tmp;
                        index <= index + 1'b1;
                        state <= S_EXP_PREP;
                    end else begin
                        exp_work <= exp_next_tmp;
                        steps_left <= steps_left - 1'b1;
                    end
                end

                S_NORMALIZE: begin
                    product_tmp = exp_mem[index] * 32'd7;
                    if (index < key_count) begin
                        probability_mem[index] <= product_tmp / total_exp;
                        remainder_mem[index] <= product_tmp % total_exp;
                        floor_sum <= floor_sum + (product_tmp / total_exp);
                        if (index == key_count - 1'b1) begin
                            if (floor_sum + (product_tmp / total_exp) == 7) begin
                                state <= S_FINISH;
                            end else begin
                                missing <= 7 - (floor_sum + (product_tmp / total_exp));
                                state <= S_AWARD_SCAN;
                            end
                        end else begin
                            index <= index + 1'b1;
                        end
                    end
                end

                S_AWARD_SCAN: begin
                    best_found_tmp = 0;
                    best_rem_tmp = 0;
                    best_tmp = 0;
                    for (i=0; i<MAX_KEYS; i=i+1) begin
                        if (i < key_count && mask_mem[i] && !awarded[i] &&
                            (!best_found_tmp || remainder_mem[i] > best_rem_tmp)) begin
                            best_found_tmp = 1;
                            best_rem_tmp = remainder_mem[i];
                            best_tmp = i;
                        end
                    end
                    if (!best_found_tmp) begin
                        error <= 1; state <= S_IDLE; done <= 1;
                    end else begin
                        best_index <= best_tmp;
                        state <= S_AWARD_COMMIT;
                    end
                end

                S_AWARD_COMMIT: begin
                    probability_mem[best_index] <= probability_mem[best_index] + 1'b1;
                    awarded[best_index] <= 1;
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
                default: begin state <= S_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule


module orcus_v2_integer_rmsnorm #(
    parameter MAX_LANES = 1023
) (
    input wire clk, input wire rst, input wire start,
    input wire [9:0] length,
    input wire [MAX_LANES*4-1:0] x_packed,
    input wire [MAX_LANES*4-1:0] gamma_packed,
    output reg [MAX_LANES*4-1:0] y_packed,
    output reg busy, output reg done, output reg error
);
    localparam R_IDLE=2'd0, R_SUM=2'd1, R_NORM=2'd2, R_FINISH=2'd3;
    reg [1:0] state;
    reg signed [3:0] x_mem [0:MAX_LANES-1];
    reg signed [3:0] gamma_mem [0:MAX_LANES-1];
    reg [23:0] sum_sq;
    reg [9:0] index;
    reg [15:0] denom_q8;
    integer i;
    reg signed [4:0] x_tmp, gamma_tmp;
    reg [4:0] abs_x_tmp;
    reg [23:0] square_tmp;
    reg [23:0] sum_tmp;
    reg [31:0] scaled_tmp;
    reg [15:0] denom_tmp;
    integer numerator_tmp, abs_num_tmp, quotient_tmp, remainder_tmp, result_tmp;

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

    assign busy = (state != R_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= R_IDLE; done <= 0; error <= 0;
            y_packed <= 0; sum_sq <= 0; index <= 0; denom_q8 <= 0;
        end else begin
            done <= 0; error <= 0;
            case (state)
                R_IDLE: if (start) begin
                    if (length == 0 || length > MAX_LANES) begin
                        error <= 1; done <= 1;
                    end else begin
                        for (i=0; i<MAX_LANES; i=i+1) begin
                            x_mem[i] <= $signed(x_packed[i*4 +: 4]);
                            gamma_mem[i] <= $signed(gamma_packed[i*4 +: 4]);
                        end
                        y_packed <= 0; sum_sq <= 0; index <= 0;
                        state <= R_SUM;
                    end
                end

                R_SUM: begin
                    x_tmp = x_mem[index];
                    // Avoid mixed signed/unsigned sizing: -1 was coerced to 31,
                    // yielding 31*31=961. Square an explicit positive magnitude.
                    abs_x_tmp = (x_tmp < 0) ? -x_tmp : x_tmp;
                    square_tmp = abs_x_tmp * abs_x_tmp;
                    sum_tmp = sum_sq + square_tmp;
                    sum_sq <= sum_tmp;
                    if (index == length - 1'b1) begin
                        scaled_tmp = ({8'd0,sum_tmp} << 16) / length;
                        denom_tmp = isqrt32(scaled_tmp);
                        denom_q8 <= denom_tmp;
                        index <= 0;
                        if (denom_tmp == 0) state <= R_FINISH;
                        else state <= R_NORM;
                    end else begin
                        index <= index + 1'b1;
                    end
                end

                R_NORM: begin
                    x_tmp = x_mem[index];
                    gamma_tmp = gamma_mem[index];
                    numerator_tmp = x_tmp * gamma_tmp * 1024;
                    abs_num_tmp = numerator_tmp < 0 ? -numerator_tmp : numerator_tmp;
                    quotient_tmp = abs_num_tmp / denom_q8;
                    remainder_tmp = abs_num_tmp % denom_q8;
                    if (2 * remainder_tmp >= denom_q8)
                        quotient_tmp = quotient_tmp + 1;
                    result_tmp = numerator_tmp < 0 ? -quotient_tmp : quotient_tmp;
                    if (result_tmp > 7) result_tmp = 7;
                    if (result_tmp < -8) result_tmp = -8;
                    y_packed[index*4 +: 4] <= result_tmp[3:0];
                    if (index == length - 1'b1) state <= R_FINISH;
                    else index <= index + 1'b1;
                end

                R_FINISH: begin
                    done <= 1;
                    state <= R_IDLE;
                end
                default: begin state <= R_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule
