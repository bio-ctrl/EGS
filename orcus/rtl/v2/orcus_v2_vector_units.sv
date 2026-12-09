// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
module orcus_v2_integer_softmax #(parameter MAX_KEYS = 256) (
    input wire clk, input wire rst, input wire start,
    input wire [8:0] key_count,
    input wire [MAX_KEYS*32-1:0] scores_packed,
    input wire [MAX_KEYS-1:0] allowed_mask,
    output reg [MAX_KEYS*4-1:0] probabilities_packed,
    output wire busy, output reg done, output reg error
);
    localparam S_IDLE=3'd0, S_MAX_SCAN=3'd1, S_EXP_SUM=3'd2,
               S_NORMALIZE=3'd3, S_AWARD_SCAN=3'd4, S_AWARD_COMMIT=3'd5, S_FINISH=3'd6;
    reg [2:0] state;
    reg [8:0] key_count_q, scan_idx, best_index;
    reg [MAX_KEYS*32-1:0] score_sr;
    reg [MAX_KEYS*13-1:0] exp_sr;
    reg [MAX_KEYS*22-1:0] rem_sr, rem_saved;
    reg [MAX_KEYS*4-1:0]  prob_saved;
    reg [MAX_KEYS-1:0]    mask_sr, mask_saved;
    reg [MAX_KEYS-1:0]    awarded_sr, awarded_saved;
    reg [15:0]            exp_we_sr;
    reg [31:0]            norm_we_sr;
    reg signed [31:0] max_val;
    reg [21:0] total_exp, best_remainder;
    reg [3:0] floor_sum, missing;
    reg best_found;

    function [12:0] exp_lut; input [6:0] steps; begin case (steps)
        7'd0: exp_lut = 13'd4096; 7'd1: exp_lut = 13'd3856; 7'd2: exp_lut = 13'd3630; 7'd3: exp_lut = 13'd3417;
        7'd4: exp_lut = 13'd3217; 7'd5: exp_lut = 13'd3029; 7'd6: exp_lut = 13'd2852; 7'd7: exp_lut = 13'd2685;
        7'd8: exp_lut = 13'd2528; 7'd9: exp_lut = 13'd2380; 7'd10: exp_lut = 13'd2241; 7'd11: exp_lut = 13'd2110;
        7'd12: exp_lut = 13'd1986; 7'd13: exp_lut = 13'd1870; 7'd14: exp_lut = 13'd1760; 7'd15: exp_lut = 13'd1657;
        7'd16: exp_lut = 13'd1560; 7'd17: exp_lut = 13'd1469; 7'd18: exp_lut = 13'd1383; 7'd19: exp_lut = 13'd1302;
        7'd20: exp_lut = 13'd1226; 7'd21: exp_lut = 13'd1154; 7'd22: exp_lut = 13'd1086; 7'd23: exp_lut = 13'd1022;
        7'd24: exp_lut = 13'd962; 7'd25: exp_lut = 13'd906; 7'd26: exp_lut = 13'd853; 7'd27: exp_lut = 13'd803;
        7'd28: exp_lut = 13'd756; 7'd29: exp_lut = 13'd712; 7'd30: exp_lut = 13'd670; 7'd31: exp_lut = 13'd631;
        7'd32: exp_lut = 13'd594; 7'd33: exp_lut = 13'd559; 7'd34: exp_lut = 13'd526; 7'd35: exp_lut = 13'd495;
        7'd36: exp_lut = 13'd466; 7'd37: exp_lut = 13'd439; 7'd38: exp_lut = 13'd413; 7'd39: exp_lut = 13'd389;
        7'd40: exp_lut = 13'd366; 7'd41: exp_lut = 13'd345; 7'd42: exp_lut = 13'd325; 7'd43: exp_lut = 13'd306;
        7'd44: exp_lut = 13'd288; 7'd45: exp_lut = 13'd271; 7'd46: exp_lut = 13'd255; 7'd47: exp_lut = 13'd240;
        7'd48: exp_lut = 13'd226; 7'd49: exp_lut = 13'd213; 7'd50: exp_lut = 13'd201; 7'd51: exp_lut = 13'd189;
        7'd52: exp_lut = 13'd178; 7'd53: exp_lut = 13'd168; 7'd54: exp_lut = 13'd158; 7'd55: exp_lut = 13'd149;
        7'd56: exp_lut = 13'd140; 7'd57: exp_lut = 13'd132; 7'd58: exp_lut = 13'd124; 7'd59: exp_lut = 13'd117;
        7'd60: exp_lut = 13'd110; 7'd61: exp_lut = 13'd104; 7'd62: exp_lut = 13'd98; 7'd63: exp_lut = 13'd92;
        7'd64: exp_lut = 13'd87; 7'd65: exp_lut = 13'd82; 7'd66: exp_lut = 13'd77; 7'd67: exp_lut = 13'd72;
        7'd68: exp_lut = 13'd68; 7'd69: exp_lut = 13'd64; 7'd70: exp_lut = 13'd60; 7'd71: exp_lut = 13'd56;
        7'd72: exp_lut = 13'd53; 7'd73: exp_lut = 13'd50; 7'd74: exp_lut = 13'd47; 7'd75: exp_lut = 13'd44;
        7'd76: exp_lut = 13'd41; 7'd77: exp_lut = 13'd39; 7'd78: exp_lut = 13'd37; 7'd79: exp_lut = 13'd35;
        7'd80: exp_lut = 13'd33; 7'd81: exp_lut = 13'd31; 7'd82: exp_lut = 13'd29; 7'd83: exp_lut = 13'd27;
        7'd84: exp_lut = 13'd25; 7'd85: exp_lut = 13'd24; 7'd86: exp_lut = 13'd23; 7'd87: exp_lut = 13'd22;
        7'd88: exp_lut = 13'd21; 7'd89: exp_lut = 13'd20; 7'd90: exp_lut = 13'd19; 7'd91: exp_lut = 13'd18;
        7'd92: exp_lut = 13'd17; 7'd93: exp_lut = 13'd16; 7'd94: exp_lut = 13'd15; 7'd95: exp_lut = 13'd14;
        7'd96: exp_lut = 13'd13; 7'd97: exp_lut = 13'd12; 7'd98: exp_lut = 13'd11; 7'd99: exp_lut = 13'd10;
        7'd100: exp_lut = 13'd9; 7'd101: exp_lut = 13'd8; 7'd102: exp_lut = 13'd8; 7'd103: exp_lut = 13'd8;
        7'd104: exp_lut = 13'd8; 7'd105: exp_lut = 13'd8; 7'd106: exp_lut = 13'd8; 7'd107: exp_lut = 13'd8;
        7'd108: exp_lut = 13'd8; 7'd109: exp_lut = 13'd8; 7'd110: exp_lut = 13'd8; 7'd111: exp_lut = 13'd8;
        7'd112: exp_lut = 13'd8;
        default: exp_lut = 13'd0;
    endcase end endfunction
    integer i, allowed_cnt;
    reg signed [31:0] max_chunk;
    reg signed [32:0] diff_tmp;
    reg [12:0] e_val;
    reg [16*13-1:0] exp_chunk;
    reg [21:0] sum_chunk, best_rem_chunk;
    reg [8:0] best_idx_chunk;
    reg best_fnd_chunk;
    reg [3:0] grp_sum;
    reg [31:0] prob_chunk;
    reg [175:0] rem_chunk;

    function [37:0] divmod16_22;
        input [15:0] num; input [21:0] den;
        reg [15:0] q; reg [22:0] rem; integer k;
        begin q = 0; rem = 0;
            for (k=15; k>=0; k=k-1) begin
                rem = {rem[21:0], num[k]};
                if (rem >= {1'b0, den}) begin rem = rem - {1'b0, den}; q[k] = 1'b1; end
            end
            divmod16_22 = {q, rem[21:0]};
        end
    endfunction

    reg [37:0] dm_tmp; reg [15:0] p_tmp, q_tmp; reg [21:0] r_tmp;
    reg [MAX_KEYS-1:0] init_mask;
    reg [MAX_KEYS*13-1:0] next_exp_sr;
    reg [MAX_KEYS*4-1:0]  next_prob_saved;
    reg [MAX_KEYS*22-1:0] next_rem_saved;

    assign busy = (state != S_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE; done <= 0; error <= 0; probabilities_packed <= 0;
            key_count_q <= 0; scan_idx <= 0; max_val <= 0; total_exp <= 0;
            floor_sum <= 0; missing <= 0; best_index <= 0; best_remainder <= 0; best_found <= 0;
            score_sr <= 0; exp_sr <= 0; rem_sr <= 0; rem_saved <= 0;
            prob_saved <= 0; mask_sr <= 0; mask_saved <= 0;
            awarded_sr <= 0; awarded_saved <= 0; exp_we_sr <= 0; norm_we_sr <= 0;
        end else begin
            done <= 0; error <= 0;
            case (state)
                S_IDLE: if (start) begin
                    allowed_cnt = 0; init_mask = 0;
                    for (i=0; i<MAX_KEYS; i=i+1)
                        if ((i < key_count) && allowed_mask[i]) begin init_mask[i] = 1'b1; allowed_cnt = allowed_cnt + 1; end
                    probabilities_packed <= 0;
                    if (key_count == 0 || key_count > MAX_KEYS || allowed_cnt == 0) begin error <= 1; done <= 1; end
                    else begin
                        key_count_q <= key_count; score_sr <= scores_packed;
                        mask_sr <= init_mask; mask_saved <= init_mask; exp_sr <= 0;
                        rem_sr <= 0; rem_saved <= 0; prob_saved <= 0;
                        awarded_sr <= 0; awarded_saved <= 0;
                        max_val <= -32'sd2147483647 - 32'sd1; scan_idx <= 0; state <= S_MAX_SCAN;
                    end
                end
                S_MAX_SCAN: begin
                    max_chunk = max_val;
                    for (i=0; i<16; i=i+1)
                        if (((scan_idx + i) < key_count_q) && mask_sr[i] && ($signed(score_sr[i*32 +: 32]) > max_chunk))
                            max_chunk = $signed(score_sr[i*32 +: 32]);
                    max_val <= max_chunk;
                    if ((scan_idx + 9'd16) >= key_count_q) begin
                        total_exp <= 0; scan_idx <= 0; score_sr <= scores_packed; mask_sr <= mask_saved;
                        exp_sr <= 0; exp_we_sr <= 16'd1; state <= S_EXP_SUM;
                    end else begin
                        scan_idx <= scan_idx + 9'd16;
                        score_sr <= (score_sr >> 512);
                        mask_sr <= (mask_sr >> 16);
                    end
                end
                S_EXP_SUM: begin
                    sum_chunk = total_exp; exp_chunk = 0;
                    for (i=0; i<16; i=i+1) begin
                        if (((scan_idx + i) < key_count_q) && mask_sr[i]) begin
                            diff_tmp = $signed(max_val) - $signed(score_sr[i*32 +: 32]);
                            e_val = (diff_tmp >= 33'sd8) ? 13'd0 : exp_lut(diff_tmp[2:0] << 4);
                        end else e_val = 13'd0;
                        if ((scan_idx + i) < key_count_q) begin exp_chunk[i*13 +: 13] = e_val; sum_chunk = sum_chunk + e_val; end
                    end
                    total_exp <= sum_chunk;
                    next_exp_sr = exp_sr;
                    for (i=0; i<16; i=i+1)
                        if (exp_we_sr[i] && ((i * 16) < MAX_KEYS)) next_exp_sr[i*208 +: 208] = exp_chunk;
                    exp_sr <= next_exp_sr;
                    if ((scan_idx + 9'd16) >= key_count_q) begin
                        if (sum_chunk == 0) begin error <= 1; done <= 1; state <= S_IDLE; end
                        else begin
                            floor_sum <= 0; scan_idx <= 0;
                            prob_saved <= 0; rem_saved <= 0; norm_we_sr <= 32'd1; state <= S_NORMALIZE;
                        end
                    end else begin
                        scan_idx <= scan_idx + 9'd16; exp_we_sr <= {exp_we_sr[14:0], 1'b0};
                        score_sr <= (score_sr >> 512); mask_sr <= (mask_sr >> 16);
                    end
                end
                S_NORMALIZE: begin
                    grp_sum = 0; prob_chunk = 0; rem_chunk = 0;
                    for (i=0; i<8; i=i+1)
                        if ((scan_idx + i) < key_count_q) begin
                            p_tmp = exp_sr[i*13 +: 13] * 16'd7; dm_tmp = divmod16_22(p_tmp, total_exp);
                            q_tmp = dm_tmp[37:22]; r_tmp = dm_tmp[21:0];
                            prob_chunk[i*4 +: 4] = q_tmp[3:0]; rem_chunk[i*22 +: 22] = r_tmp; grp_sum = grp_sum + q_tmp[3:0];
                        end
                    floor_sum <= floor_sum + grp_sum;
                    next_prob_saved = prob_saved; next_rem_saved = rem_saved;
                    for (i=0; i<32; i=i+1)
                        if (norm_we_sr[i] && ((i * 8) < MAX_KEYS)) begin
                            next_prob_saved[i*32 +: 32] = prob_chunk; next_rem_saved[i*176 +: 176] = rem_chunk;
                        end
                    prob_saved <= next_prob_saved; rem_saved <= next_rem_saved;
                    if ((scan_idx + 9'd8) >= key_count_q) begin
                        if ((floor_sum + grp_sum) == 4'd7) state <= S_FINISH;
                        else begin
                            missing <= 4'd7 - (floor_sum + grp_sum); best_found <= 0; best_index <= 0; best_remainder <= 0;
                            scan_idx <= 0; rem_sr <= next_rem_saved; mask_sr <= mask_saved; awarded_sr <= awarded_saved; state <= S_AWARD_SCAN;
                        end
                    end else begin
                        exp_sr <= (exp_sr >> 104); norm_we_sr <= {norm_we_sr[30:0], 1'b0}; scan_idx <= scan_idx + 9'd8;
                    end
                end
                S_AWARD_SCAN: begin
                    best_fnd_chunk = best_found; best_idx_chunk = best_index; best_rem_chunk = best_remainder;
                    for (i=0; i<16; i=i+1)
                        if (((scan_idx + i) < key_count_q) && mask_sr[i] && !awarded_sr[i] && (!best_fnd_chunk || (rem_sr[i*22 +: 22] > best_rem_chunk))) begin
                            best_fnd_chunk = 1'b1; best_idx_chunk = scan_idx + i; best_rem_chunk = rem_sr[i*22 +: 22];
                        end
                    best_found <= best_fnd_chunk; best_index <= best_idx_chunk; best_remainder <= best_rem_chunk;
                    if ((scan_idx + 9'd16) >= key_count_q) state <= S_AWARD_COMMIT;
                    else begin
                        scan_idx <= scan_idx + 9'd16;
                        rem_sr <= (rem_sr >> 352); mask_sr <= (mask_sr >> 16); awarded_sr <= (awarded_sr >> 16);
                    end
                end
                S_AWARD_COMMIT: begin
                    if (!best_found) begin error <= 1; done <= 1; state <= S_IDLE; end
                    else begin
                        for (i=0; i<MAX_KEYS; i=i+1)
                            if (best_index[7:0] == i[7:0]) begin prob_saved[i*4 +: 4] <= prob_saved[i*4 +: 4] + 4'd1; awarded_saved[i] <= 1'b1; end
                        if (missing == 4'd1) begin missing <= 0; state <= S_FINISH; end
                        else begin
                            missing <= missing - 4'd1; best_found <= 0; best_index <= 0; best_remainder <= 0; scan_idx <= 0;
                            rem_sr <= rem_saved; mask_sr <= mask_saved;
                            for (i=0; i<MAX_KEYS; i=i+1) awarded_sr[i] <= awarded_saved[i] || (best_index[7:0] == i[7:0]);
                            state <= S_AWARD_SCAN;
                        end
                    end
                end
                S_FINISH: begin probabilities_packed <= prob_saved; done <= 1; state <= S_IDLE; end
                default: begin state <= S_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule
module orcus_v2_integer_rmsnorm #(parameter MAX_LANES = 256) (
    input wire clk, input wire rst, input wire start,
    input wire [9:0] length,
    input wire [MAX_LANES*4-1:0] x_packed,
    input wire [MAX_LANES*4-1:0] gamma_packed,
    output reg [MAX_LANES*4-1:0] y_packed,
    output wire busy, output reg done, output reg error
);
    localparam R_IDLE=3'd0, R_SUM_SQ=3'd1, R_ISQRT=3'd2, R_NORMALIZE=3'd3, R_FINISH=3'd4;
    reg [2:0] state;
    reg [MAX_LANES*4-1:0] x_sr, gamma_sr;
    reg [MAX_LANES-1:0] out_we_sr;
    reg [9:0] length_q, index;
    reg [15:0] sum_sq, denom_q8;
    integer i;
    reg signed [4:0] x_tmp;
    reg [4:0] abs_x_tmp;
    reg [15:0] sum_chunk;

    function [15:0] isqrt32;
        input [31:0] value;
        reg [31:0] op, root, rem, trial; integer j;
        begin op = value; root = 0; rem = 0;
            for (j=0; j<16; j=j+1) begin
                rem = (rem << 2) | (op >> 30); op = op << 2; root = root << 1; trial = (root << 1) | 1;
                if (rem >= trial) begin rem = rem - trial; root = root + 1; end
            end
            isqrt32 = root[15:0];
        end
    endfunction

    wire signed [3:0] cur_x = $signed(x_sr[3:0]);
    wire signed [3:0] cur_g = $signed(gamma_sr[3:0]);
    wire signed [18:0] cur_num = cur_x * cur_g * 19'sd1024;
    wire [17:0] cur_mag = cur_num[18] ? (~cur_num[17:0] + 18'd1) : cur_num[17:0];

    function [33:0] divmod18_16;
        input [17:0] num; input [15:0] den;
        reg [17:0] q; reg [16:0] rem; integer k;
        begin q = 0; rem = 0;
            for (k=17; k>=0; k=k-1) begin
                rem = {rem[15:0], num[k]};
                if (rem >= {1'b0, den}) begin rem = rem - {1'b0, den}; q[k] = 1'b1; end
            end
            divmod18_16 = {q, rem[15:0]};
        end
    endfunction

    function [31:0] udiv32_10;
        input [31:0] num; input [9:0] den;
        reg [31:0] q; reg [10:0] rem; integer k;
        begin q = 0; rem = 0;
            for (k=31; k>=0; k=k-1) begin
                rem = {rem[9:0], num[k]};
                if (rem >= {1'b0, den}) begin rem = rem - {1'b0, den}; q[k] = 1'b1; end
            end
            udiv32_10 = q;
        end
    endfunction

    wire [33:0] cur_dm = divmod18_16(cur_mag, denom_q8);
    wire [17:0] cur_quot = cur_dm[33:16];
    wire [15:0] cur_rem  = cur_dm[15:0];
    wire [17:0] cur_round = ({1'b0, cur_rem, 1'b0} >= {2'b00, denom_q8}) ? (cur_quot + 18'd1) : cur_quot;
    wire signed [18:0] cur_signed = cur_num[18] ? -$signed({1'b0, cur_round}) : $signed({1'b0, cur_round});
    wire [3:0] cur_clamped = (cur_signed > 19'sd7) ? 4'sd7 : ((cur_signed < -19'sd8) ? -4'sd8 : cur_signed[3:0]);
    assign busy = (state != R_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= R_IDLE; done <= 0; error <= 0; y_packed <= 0;
            x_sr <= 0; gamma_sr <= 0; out_we_sr <= 0; length_q <= 0; index <= 0; sum_sq <= 0; denom_q8 <= 0;
        end else begin
            done <= 0; error <= 0;
            case (state)
                R_IDLE: if (start) begin
                    if (length == 0 || length > MAX_LANES) begin error <= 1; done <= 1; end
                    else begin
                        x_sr <= x_packed; gamma_sr <= gamma_packed;
                        y_packed <= 0; length_q <= length; index <= 0; sum_sq <= 0; state <= R_SUM_SQ;
                    end
                end
                R_SUM_SQ: begin
                    sum_chunk = sum_sq;
                    for (i=0; i<16; i=i+1)
                        if ((index + i) < length_q) begin
                            x_tmp = $signed(x_sr[i*4 +: 4]);
                            abs_x_tmp = x_tmp[4] ? (~x_tmp + 5'd1) : x_tmp;
                            sum_chunk = sum_chunk + (abs_x_tmp * abs_x_tmp);
                        end
                    sum_sq <= sum_chunk;
                    if ((index + 10'd16) >= length_q) state <= R_ISQRT;
                    else begin index <= index + 10'd16; x_sr <= (x_sr >> 64); end
                end
                R_ISQRT: begin
                    if (sum_sq == 0) begin denom_q8 <= 0; state <= R_FINISH; end
                    else begin
                        denom_q8 <= isqrt32(udiv32_10(({16'd0, sum_sq} << 16), length_q));
                        if (isqrt32(udiv32_10(({16'd0, sum_sq} << 16), length_q)) == 0) state <= R_FINISH;
                        else begin index <= 0; x_sr <= x_packed; gamma_sr <= gamma_packed; out_we_sr <= {{(MAX_LANES-1){1'b0}}, 1'b1}; state <= R_NORMALIZE; end
                    end
                end
                R_NORMALIZE: begin
                    for (i=0; i<MAX_LANES; i=i+1) if (out_we_sr[i]) y_packed[i*4 +: 4] <= cur_clamped;
                    if ((index + 10'd1) >= length_q) state <= R_FINISH;
                    else begin
                        index <= index + 10'd1;
                        x_sr <= (x_sr >> 4); gamma_sr <= (gamma_sr >> 4);
                        out_we_sr <= {out_we_sr[MAX_LANES-2:0], 1'b0};
                    end
                end
                R_FINISH: begin done <= 1; state <= R_IDLE; end
                default: begin state <= R_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule
