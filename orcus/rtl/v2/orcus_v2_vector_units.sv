// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
module orcus_v2_integer_softmax #(
    parameter MAX_KEYS = 256,
    parameter USE_RAM_PORT = 0
) (
    input wire clk, input wire rst, input wire start,
    input wire [8:0] key_count,
    input wire [MAX_KEYS*32-1:0] scores_packed,
    input wire [MAX_KEYS-1:0] allowed_mask,
    output wire [5:0] ext_score_addr,
    input wire [127:0] ext_score_data,
    input wire signed [31:0] ext_max_val,
    output reg [MAX_KEYS*4-1:0] probabilities_packed,
    output wire busy, output reg done, output reg error
);
    localparam S_IDLE=3'd0, S_LOAD=3'd1, S_MAX_SCAN=3'd2, S_EXP_SUM=3'd3,
               S_NORMALIZE=3'd4, S_AWARD_SCAN=3'd5, S_AWARD_COMMIT=3'd6, S_FINISH=3'd7;
    reg [2:0] state;
    reg [8:0] key_count_q, best_index;
    reg [6:0] step_idx, max_steps, fin_idx;
    reg [MAX_KEYS-1:0] mask_saved, awarded_saved;
    reg signed [31:0] max_val;
    reg [21:0] total_exp, best_remainder;
    reg [3:0] floor_sum, missing;
    reg best_found;

    reg [31:0] score_b0 [0:63], score_b1 [0:63], score_b2 [0:63], score_b3 [0:63];
    reg [12:0] exp_b0   [0:63], exp_b1   [0:63], exp_b2   [0:63], exp_b3   [0:63];
    reg [21:0] rem_b0   [0:63], rem_b1   [0:63], rem_b2   [0:63], rem_b3   [0:63];
    reg [3:0]  prob_b0  [0:63], prob_b1  [0:63], prob_b2  [0:63], prob_b3  [0:63];

    reg [5:0] rd_addr;
    reg [31:0] sc_r0, sc_r1, sc_r2, sc_r3;
    reg [12:0] ex_r0, ex_r1, ex_r2, ex_r3;
    reg [21:0] rm_r0, rm_r1, rm_r2, rm_r3;

    assign ext_score_addr = rd_addr;

    always @(posedge clk) begin
        sc_r0 <= score_b0[rd_addr]; sc_r1 <= score_b1[rd_addr];
        sc_r2 <= score_b2[rd_addr]; sc_r3 <= score_b3[rd_addr];
        ex_r0 <= exp_b0[rd_addr];   ex_r1 <= exp_b1[rd_addr];
        ex_r2 <= exp_b2[rd_addr];   ex_r3 <= exp_b3[rd_addr];
        rm_r0 <= rem_b0[rd_addr];   rm_r1 <= rem_b1[rd_addr];
        rm_r2 <= rem_b2[rd_addr];   rm_r3 <= rem_b3[rd_addr];
    end

    wire [31:0] cur_s0 = USE_RAM_PORT ? ext_score_data[31:0]   : sc_r0;
    wire [31:0] cur_s1 = USE_RAM_PORT ? ext_score_data[63:32]  : sc_r1;
    wire [31:0] cur_s2 = USE_RAM_PORT ? ext_score_data[95:64]  : sc_r2;
    wire [31:0] cur_s3 = USE_RAM_PORT ? ext_score_data[127:96] : sc_r3;

    function [12:0] exp_lut; input [6:0] steps; begin case (steps)
        7'd0: exp_lut = 13'd4096; 7'd1: exp_lut = 13'd3856; 7'd2: exp_lut = 13'd3630; 7'd3: exp_lut = 13'd3417;
        7'd4: exp_lut = 13'd3217; 7'd5: exp_lut = 13'd3029; 7'd6: exp_lut = 13'd2852; 7'd7: exp_lut = 13'd2685;
        7'd8: exp_lut = 13'd2528; 7'd9: exp_lut = 13'd2380; 7'd10: exp_lut = 13'd2241; 7'd11: exp_lut = 13'd2110;
        7'd12: exp_lut = 13'd1986; 7'd13: exp_lut = 13'd1870; 7'd14: exp_lut = 13'd1760; 7'd15: exp_lut = 13'd1657;
        7'd16: exp_lut = 13'd1560; 7'd17: exp_lut = 13'd1469; 7'd18: exp_lut = 13'd1383; 7'd19: exp_lut = 13'd1302;
        7'd20: exp_lut = 13'd1226; 7'd21: exp_lut = 13'd1154; 7'd22: exp_lut = 13'd1086; 7'd23: exp_lut = 13'd1022;
        7'd24: exp_lut = 13'd962;  7'd25: exp_lut = 13'd906;  7'd26: exp_lut = 13'd853;  7'd27: exp_lut = 13'd803;
        7'd28: exp_lut = 13'd756;  7'd29: exp_lut = 13'd712;  7'd30: exp_lut = 13'd670;  7'd31: exp_lut = 13'd631;
        7'd32: exp_lut = 13'd594;  7'd33: exp_lut = 13'd559;  7'd34: exp_lut = 13'd526;  7'd35: exp_lut = 13'd495;
        7'd36: exp_lut = 13'd466;  7'd37: exp_lut = 13'd439;  7'd38: exp_lut = 13'd413;  7'd39: exp_lut = 13'd389;
        7'd40: exp_lut = 13'd366;  7'd41: exp_lut = 13'd345;  7'd42: exp_lut = 13'd325;  7'd43: exp_lut = 13'd306;
        7'd44: exp_lut = 13'd288;  7'd45: exp_lut = 13'd271;  7'd46: exp_lut = 13'd255;  7'd47: exp_lut = 13'd240;
        7'd48: exp_lut = 13'd226;  7'd49: exp_lut = 13'd213;  7'd50: exp_lut = 13'd201;  7'd51: exp_lut = 13'd189;
        7'd52: exp_lut = 13'd178;  7'd53: exp_lut = 13'd168;  7'd54: exp_lut = 13'd158;  7'd55: exp_lut = 13'd149;
        7'd56: exp_lut = 13'd140;  7'd57: exp_lut = 13'd132;  7'd58: exp_lut = 13'd124;  7'd59: exp_lut = 13'd117;
        7'd60: exp_lut = 13'd110;  7'd61: exp_lut = 13'd104;  7'd62: exp_lut = 13'd98;   7'd63: exp_lut = 13'd92;
        7'd64: exp_lut = 13'd87;   7'd65: exp_lut = 13'd82;   7'd66: exp_lut = 13'd77;   7'd67: exp_lut = 13'd72;
        7'd68: exp_lut = 13'd68;   7'd69: exp_lut = 13'd64;   7'd70: exp_lut = 13'd60;   7'd71: exp_lut = 13'd56;
        7'd72: exp_lut = 13'd53;   7'd73: exp_lut = 13'd50;   7'd74: exp_lut = 13'd47;   7'd75: exp_lut = 13'd44;
        7'd76: exp_lut = 13'd41;   7'd77: exp_lut = 13'd39;   7'd78: exp_lut = 13'd37;   7'd79: exp_lut = 13'd35;
        7'd80: exp_lut = 13'd33;   7'd81: exp_lut = 13'd31;   7'd82: exp_lut = 13'd29;   7'd83: exp_lut = 13'd27;
        7'd84: exp_lut = 13'd25;   7'd85: exp_lut = 13'd24;   7'd86: exp_lut = 13'd23;   7'd87: exp_lut = 13'd22;
        7'd88: exp_lut = 13'd21;   7'd89: exp_lut = 13'd20;   7'd90: exp_lut = 13'd19;   7'd91: exp_lut = 13'd18;
        7'd92: exp_lut = 13'd17;   7'd93: exp_lut = 13'd16;   7'd94: exp_lut = 13'd15;   7'd95: exp_lut = 13'd14;
        7'd96: exp_lut = 13'd13;   7'd97: exp_lut = 13'd12;   7'd98: exp_lut = 13'd11;   7'd99: exp_lut = 13'd10;
        7'd100: exp_lut = 13'd9;   7'd101: exp_lut = 13'd8;   7'd102: exp_lut = 13'd8;   7'd103: exp_lut = 13'd8;
        7'd104: exp_lut = 13'd8;   7'd105: exp_lut = 13'd8;   7'd106: exp_lut = 13'd8;   7'd107: exp_lut = 13'd8;
        7'd108: exp_lut = 13'd8;   7'd109: exp_lut = 13'd8;   7'd110: exp_lut = 13'd8;   7'd111: exp_lut = 13'd8;
        7'd112: exp_lut = 13'd8;
        default: exp_lut = 13'd0;
    endcase end endfunction

    function [37:0] divmod16_22;
        input [15:0] num; input [21:0] den;
        reg [15:0] q; reg [22:0] rem; integer k;
        begin q = 0; rem = {10'd0, num[14:3]};
            for (k=2; k>=0; k=k-1) begin
                rem = {rem[21:0], num[k]};
                if (rem >= {1'b0, den}) begin rem = rem - {1'b0, den}; q[k] = 1'b1; end
            end
            divmod16_22 = {q, rem[21:0]};
        end
    endfunction
    integer i, allowed_cnt;
    reg [MAX_KEYS-1:0] init_mask;
    reg [MAX_KEYS*32-1:0] load_sr;
    reg signed [31:0] max_c;
    reg signed [32:0] d0, d1, d2, d3;
    reg [12:0] e0, e1, e2, e3;
    reg [37:0] dm0, dm1, dm2, dm3;
    reg [3:0] grp_sum;
    reg [21:0] best_rem_c;
    reg [8:0] best_idx_c;
    reg best_fnd_c;

    wire [21:0] r_lane [0:3];
    assign r_lane[0] = rm_r0; assign r_lane[1] = rm_r1; assign r_lane[2] = rm_r2; assign r_lane[3] = rm_r3;
    wire [8:0] row_base = {step_idx - 7'd1, 2'b00};
    wire [5:0] wr_row = step_idx[5:0] - 6'd1;

    assign busy = (state != S_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE; done <= 0; error <= 0; probabilities_packed <= 0;
            key_count_q <= 0; step_idx <= 0; max_steps <= 0; rd_addr <= 0;
            max_val <= 0; total_exp <= 0; floor_sum <= 0; missing <= 0;
            best_index <= 0; best_remainder <= 0; best_found <= 0;
            mask_saved <= 0; awarded_saved <= 0; load_sr <= 0; fin_idx <= 0;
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
                        key_count_q <= key_count; max_steps <= (key_count + 9'd3) >> 2;
                        mask_saved <= init_mask; awarded_saved <= 0;
                        max_val <= -32'sd2147483647 - 32'sd1; step_idx <= 0;
                        if (USE_RAM_PORT) begin max_val <= ext_max_val; total_exp <= 0; rd_addr <= 6'd0; state <= S_EXP_SUM; end
                        else begin load_sr <= scores_packed; state <= S_LOAD; end
                    end
                end
                S_LOAD: begin
                    score_b0[step_idx[5:0]] <= load_sr[31:0];   score_b1[step_idx[5:0]] <= load_sr[63:32];
                    score_b2[step_idx[5:0]] <= load_sr[95:64];  score_b3[step_idx[5:0]] <= load_sr[127:96];
                    max_c = max_val;
                    if (({step_idx, 2'b00} + 9'd0 < key_count_q) && mask_saved[{step_idx, 2'b00} + 9'd0] && ($signed(load_sr[31:0])   > max_c)) max_c = $signed(load_sr[31:0]);
                    if (({step_idx, 2'b00} + 9'd1 < key_count_q) && mask_saved[{step_idx, 2'b00} + 9'd1] && ($signed(load_sr[63:32])  > max_c)) max_c = $signed(load_sr[63:32]);
                    if (({step_idx, 2'b00} + 9'd2 < key_count_q) && mask_saved[{step_idx, 2'b00} + 9'd2] && ($signed(load_sr[95:64])  > max_c)) max_c = $signed(load_sr[95:64]);
                    if (({step_idx, 2'b00} + 9'd3 < key_count_q) && mask_saved[{step_idx, 2'b00} + 9'd3] && ($signed(load_sr[127:96]) > max_c)) max_c = $signed(load_sr[127:96]);
                    max_val <= max_c;
                    if (step_idx + 7'd1 >= max_steps) begin total_exp <= 0; step_idx <= 0; rd_addr <= 6'd0; state <= S_EXP_SUM; end
                    else begin step_idx <= step_idx + 7'd1; load_sr <= (load_sr >> 128); end
                end
                S_EXP_SUM: begin
                    if (step_idx == 0) begin rd_addr <= 6'd1; step_idx <= 7'd1; end
                    else begin
                        d0 = $signed(max_val) - $signed(cur_s0); d1 = $signed(max_val) - $signed(cur_s1);
                        d2 = $signed(max_val) - $signed(cur_s2); d3 = $signed(max_val) - $signed(cur_s3);
                        e0 = (((row_base + 0) < key_count_q) && mask_saved[row_base + 0] && (d0 < 33'sd8)) ? exp_lut(d0[2:0] << 4) : 13'd0;
                        e1 = (((row_base + 1) < key_count_q) && mask_saved[row_base + 1] && (d1 < 33'sd8)) ? exp_lut(d1[2:0] << 4) : 13'd0;
                        e2 = (((row_base + 2) < key_count_q) && mask_saved[row_base + 2] && (d2 < 33'sd8)) ? exp_lut(d2[2:0] << 4) : 13'd0;
                        e3 = (((row_base + 3) < key_count_q) && mask_saved[row_base + 3] && (d3 < 33'sd8)) ? exp_lut(d3[2:0] << 4) : 13'd0;
                        exp_b0[wr_row] <= e0; exp_b1[wr_row] <= e1; exp_b2[wr_row] <= e2; exp_b3[wr_row] <= e3;
                        total_exp <= total_exp + e0 + e1 + e2 + e3;
                        if (step_idx >= max_steps) begin
                            if ((total_exp + e0 + e1 + e2 + e3) == 0) begin error <= 1; done <= 1; state <= S_IDLE; end
                            else begin
                                floor_sum <= 0; best_found <= 0; best_index <= 0; best_remainder <= 0;
                                step_idx <= 0; rd_addr <= 6'd0; state <= S_NORMALIZE;
                            end
                        end else begin rd_addr <= step_idx[5:0] + 6'd1; step_idx <= step_idx + 7'd1; end
                    end
                end
                S_NORMALIZE: begin
                    if (step_idx == 0) begin rd_addr <= 6'd1; step_idx <= 7'd1; end
                    else begin
                        dm0 = ((row_base + 0) < key_count_q) ? divmod16_22(ex_r0 * 16'd7, total_exp) : 38'd0;
                        dm1 = ((row_base + 1) < key_count_q) ? divmod16_22(ex_r1 * 16'd7, total_exp) : 38'd0;
                        dm2 = ((row_base + 2) < key_count_q) ? divmod16_22(ex_r2 * 16'd7, total_exp) : 38'd0;
                        dm3 = ((row_base + 3) < key_count_q) ? divmod16_22(ex_r3 * 16'd7, total_exp) : 38'd0;
                        prob_b0[wr_row] <= dm0[25:22]; prob_b1[wr_row] <= dm1[25:22];
                        prob_b2[wr_row] <= dm2[25:22]; prob_b3[wr_row] <= dm3[25:22];
                        rem_b0[wr_row]  <= dm0[21:0];  rem_b1[wr_row]  <= dm1[21:0];
                        rem_b2[wr_row]  <= dm2[21:0];  rem_b3[wr_row]  <= dm3[21:0];
                        best_fnd_c = best_found; best_idx_c = best_index; best_rem_c = best_remainder;
                        if (((row_base + 0) < key_count_q) && mask_saved[row_base + 0] && (!best_fnd_c || (dm0[21:0] > best_rem_c))) begin best_fnd_c = 1'b1; best_idx_c = row_base + 0; best_rem_c = dm0[21:0]; end
                        if (((row_base + 1) < key_count_q) && mask_saved[row_base + 1] && (!best_fnd_c || (dm1[21:0] > best_rem_c))) begin best_fnd_c = 1'b1; best_idx_c = row_base + 1; best_rem_c = dm1[21:0]; end
                        if (((row_base + 2) < key_count_q) && mask_saved[row_base + 2] && (!best_fnd_c || (dm2[21:0] > best_rem_c))) begin best_fnd_c = 1'b1; best_idx_c = row_base + 2; best_rem_c = dm2[21:0]; end
                        if (((row_base + 3) < key_count_q) && mask_saved[row_base + 3] && (!best_fnd_c || (dm3[21:0] > best_rem_c))) begin best_fnd_c = 1'b1; best_idx_c = row_base + 3; best_rem_c = dm3[21:0]; end
                        best_found <= best_fnd_c; best_index <= best_idx_c; best_remainder <= best_rem_c;
                        grp_sum = dm0[25:22] + dm1[25:22] + dm2[25:22] + dm3[25:22];
                        floor_sum <= floor_sum + grp_sum;
                        if (step_idx >= max_steps) begin
                            if ((floor_sum + grp_sum) == 4'd7) begin fin_idx <= 0; rd_addr <= 6'd0; state <= S_FINISH; end
                            else begin missing <= 4'd7 - (floor_sum + grp_sum); state <= S_AWARD_COMMIT; end
                        end else begin rd_addr <= step_idx[5:0] + 6'd1; step_idx <= step_idx + 7'd1; end
                    end
                end
                S_AWARD_SCAN: begin
                    best_fnd_c = best_found; best_idx_c = best_index; best_rem_c = best_remainder;
                    for (i=0; i<32; i=i+1) begin
                        if ((({step_idx[2:0], 5'd0} + i) < key_count_q) && mask_saved[{step_idx[2:0], 5'd0} + i] && !awarded_saved[{step_idx[2:0], 5'd0} + i]) begin
                            case (i[1:0])
                                2'd0: if (!best_fnd_c || (rem_b0[{step_idx[2:0], i[4:2]}] > best_rem_c)) begin best_fnd_c = 1'b1; best_idx_c = {step_idx[2:0], 5'd0} + i; best_rem_c = rem_b0[{step_idx[2:0], i[4:2]}]; end
                                2'd1: if (!best_fnd_c || (rem_b1[{step_idx[2:0], i[4:2]}] > best_rem_c)) begin best_fnd_c = 1'b1; best_idx_c = {step_idx[2:0], 5'd0} + i; best_rem_c = rem_b1[{step_idx[2:0], i[4:2]}]; end
                                2'd2: if (!best_fnd_c || (rem_b2[{step_idx[2:0], i[4:2]}] > best_rem_c)) begin best_fnd_c = 1'b1; best_idx_c = {step_idx[2:0], 5'd0} + i; best_rem_c = rem_b2[{step_idx[2:0], i[4:2]}]; end
                                2'd3: if (!best_fnd_c || (rem_b3[{step_idx[2:0], i[4:2]}] > best_rem_c)) begin best_fnd_c = 1'b1; best_idx_c = {step_idx[2:0], 5'd0} + i; best_rem_c = rem_b3[{step_idx[2:0], i[4:2]}]; end
                            endcase
                        end
                    end
                    best_found <= best_fnd_c; best_index <= best_idx_c; best_remainder <= best_rem_c;
                    if ({1'b0, step_idx[2:0], 3'd0} + 7'd8 >= max_steps) state <= S_AWARD_COMMIT;
                    else step_idx <= step_idx + 7'd1;
                end
                S_AWARD_COMMIT: begin
                    if (!best_found) begin error <= 1; done <= 1; state <= S_IDLE; end
                    else begin
                        case (best_index[1:0])
                            2'd0: prob_b0[best_index[7:2]] <= prob_b0[best_index[7:2]] + 4'd1;
                            2'd1: prob_b1[best_index[7:2]] <= prob_b1[best_index[7:2]] + 4'd1;
                            2'd2: prob_b2[best_index[7:2]] <= prob_b2[best_index[7:2]] + 4'd1;
                            2'd3: prob_b3[best_index[7:2]] <= prob_b3[best_index[7:2]] + 4'd1;
                        endcase
                        awarded_saved[best_index[7:0]] <= 1'b1;
                        if (missing == 4'd1) begin missing <= 0; fin_idx <= 0; rd_addr <= 6'd0; state <= S_FINISH; end
                        else begin
                            missing <= missing - 4'd1; best_found <= 0; best_index <= 0; best_remainder <= 0;
                            step_idx <= 0; rd_addr <= 6'd0; state <= S_AWARD_SCAN;
                        end
                    end
                end
                S_FINISH: begin
                    for (i=0; i<32; i=i+1) begin
                        if (({fin_idx[2:0], 5'd0} + i) < key_count_q) begin
                            case (i[1:0])
                                2'd0: probabilities_packed[({fin_idx[2:0], 5'd0} + i)*4 +: 4] <= prob_b0[{fin_idx[2:0], i[4:2]}];
                                2'd1: probabilities_packed[({fin_idx[2:0], 5'd0} + i)*4 +: 4] <= prob_b1[{fin_idx[2:0], i[4:2]}];
                                2'd2: probabilities_packed[({fin_idx[2:0], 5'd0} + i)*4 +: 4] <= prob_b2[{fin_idx[2:0], i[4:2]}];
                                2'd3: probabilities_packed[({fin_idx[2:0], 5'd0} + i)*4 +: 4] <= prob_b3[{fin_idx[2:0], i[4:2]}];
                            endcase
                        end else begin
                            probabilities_packed[({fin_idx[2:0], 5'd0} + i)*4 +: 4] <= 4'd0;
                        end
                    end
                    if ({1'b0, fin_idx[2:0], 3'd0} + 7'd8 >= max_steps) begin done <= 1; state <= S_IDLE; end
                    else begin fin_idx <= fin_idx + 7'd1; end
                end
                default: begin state <= S_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule

module orcus_v2_integer_rmsnorm #(parameter MAX_LANES = 256) (
    input wire clk, input wire rst, input wire start,
    input wire [9:0] length,
    input wire [MAX_LANES*4-1:0] x_packed, input wire [MAX_LANES*4-1:0] gamma_packed,
    output reg [MAX_LANES*4-1:0] y_packed, output wire busy, output reg done, output reg error
);
    localparam R_IDLE=3'd0, R_SUM_SQ=3'd1, R_ISQRT=3'd2, R_NORMALIZE=3'd3, R_FINISH=3'd4;
    reg [2:0] state;
    reg [MAX_LANES*4-1:0] x_sr, gamma_sr;
    reg [9:0] length_q, index;
    reg [15:0] sum_sq, denom_q8;
    integer i;
    reg signed [4:0] x_tmp;
    reg [4:0] abs_x_tmp;
    reg [15:0] sum_chunk;

    function [31:0] udiv32_10;
        input [31:0] num; input [9:0] den;
        reg [31:0] q; reg [32:0] rem; integer k;
        begin q = 0; rem = 0;
            for (k=31; k>=0; k=k-1) begin
                rem = {rem[31:0], num[k]};
                if (rem >= {23'd0, den}) begin rem = rem - {23'd0, den}; q[k] = 1'b1; end
            end
            udiv32_10 = q;
        end
    endfunction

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
    wire signed [7:0] prod_xg = cur_x * cur_g;
    wire signed [17:0] num_scaled = {{10{prod_xg[7]}}, prod_xg} <<< 10;
    wire [17:0] abs_num = num_scaled[17] ? (~num_scaled + 18'd1) : num_scaled;
    wire [17:0] half_den = {2'd0, denom_q8 >> 1};
    wire [18:0] num_rounded = {1'b0, abs_num} + {1'b0, half_den};

    function [17:0] udiv19_16;
        input [18:0] num; input [15:0] den;
        reg [17:0] q; reg [18:0] rem; integer k;
        begin q = 0; rem = 0;
            for (k=17; k>=0; k=k-1) begin
                rem = {rem[17:0], num[k]};
                if (rem >= {3'd0, den}) begin rem = rem - {3'd0, den}; q[k] = 1'b1; end
            end
            udiv19_16 = q;
        end
    endfunction

    wire [17:0] mag_q = (denom_q8 == 0) ? 18'd0 : udiv19_16(num_rounded, denom_q8);
    wire signed [18:0] signed_q = num_scaled[17] ? -$signed({1'b0, mag_q}) : $signed({1'b0, mag_q});
    wire signed [3:0] sat_y = (signed_q > 19'sd7) ? 4'sd7 : ((signed_q < -19'sd8) ? -4'sd8 : signed_q[3:0]);

    assign busy = (state != R_IDLE);

    always @(posedge clk) begin
        if (rst) begin
            state <= R_IDLE; done <= 0; error <= 0; y_packed <= 0;
            x_sr <= 0; gamma_sr <= 0; length_q <= 0; index <= 0; sum_sq <= 0; denom_q8 <= 0;
        end else begin
            done <= 0; error <= 0;
            case (state)
                R_IDLE: if (start) begin
                    y_packed <= 0;
                    if (length == 0 || length > MAX_LANES) begin error <= 1; done <= 1; end
                    else begin
                        length_q <= length; x_sr <= x_packed; gamma_sr <= gamma_packed;
                        index <= 0; sum_sq <= 0; state <= R_SUM_SQ;
                    end
                end
                R_SUM_SQ: begin
                    sum_chunk = sum_sq;
                    for (i=0; i<8; i=i+1)
                        if ((index + i) < length_q) begin
                            x_tmp = $signed(x_sr[i*4 +: 4]);
                            abs_x_tmp = x_tmp[4] ? (~x_tmp + 5'd1) : x_tmp;
                            sum_chunk = sum_chunk + (abs_x_tmp * abs_x_tmp);
                        end
                    sum_sq <= sum_chunk;
                    if ((index + 10'd8) >= length_q) begin x_sr <= x_packed; state <= R_ISQRT; end
                    else begin index <= index + 10'd8; x_sr <= (x_sr >> 32); end
                end
                R_ISQRT: begin
                    denom_q8 <= isqrt32(udiv32_10({sum_sq, 16'd0}, length_q));
                    index <= 0; state <= R_NORMALIZE;
                end
                R_NORMALIZE: begin
                    y_packed <= (y_packed >> 4) | ({{(MAX_LANES*4-4){1'b0}}, sat_y} << ((length_q - 10'd1) * 4));
                    if (index + 10'd1 >= length_q) state <= R_FINISH;
                    else begin index <= index + 10'd1; x_sr <= (x_sr >> 4); gamma_sr <= (gamma_sr >> 4); end
                end
                R_FINISH: begin done <= 1; state <= R_IDLE; end
                default: begin state <= R_IDLE; error <= 1; done <= 1; end
            endcase
        end
    end
endmodule
