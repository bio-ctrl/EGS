// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — descriptor-driven K-loop compute adapter and Bank-1 result writer.
// SRAM has one synchronous read port per bank, so each tile's 32-bit word pair is
// fetched in ascending tile order before the four-tile compute primitive is issued.
module orcus_v2_compute_engine (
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
    input  wire [7:0]   wr_grant
);
    localparam [3:0] S_IDLE         = 4'd0;
    localparam [3:0] S_READ_ISSUE   = 4'd1;
    localparam [3:0] S_READ_WAIT    = 4'd2;
    localparam [3:0] S_COMPUTE_ISSUE= 4'd3;
    localparam [3:0] S_COMPUTE_WAIT = 4'd4;
    localparam [3:0] S_WRITE_RESULT = 4'd5;

    reg [3:0] state;
    reg [8:0] weight_base_row_q;
    reg [8:0] activation_base_row_q;
    reg [8:0] result_base_row_q;
    reg [5:0] k_length_q;
    reg [5:0] k_index_q;
    reg [1:0] tile_index_q;
    reg [3:0] tile_mask_q;
    reg [79:0] accum_q;
    reg [127:0] weights_q;
    reg [127:0] activations_q;
    reg [1:0] result_index_q;

    wire compute_ready;
    wire compute_done;
    wire [79:0] compute_result;
    wire compute_req = (state == S_COMPUTE_ISSUE);
    wire [62:0] weight_end =
        {1'b0,descriptor[125:64]} + ({47'd0,descriptor[35:20]} << 4);
    wire [62:0] activation_end =
        {1'b0,descriptor[189:128]} + ({47'd0,descriptor[35:20]} << 4);
    wire [62:0] result_end = {1'b0,descriptor[253:192]} + 63'd16;
    reg signed [20:0] sum_tmp;
    reg range_bad;
    integer tile;

    assign cmd_ready = (state == S_IDLE);

    orcus_v2_compute_array_2x2 u_compute_array (
        .clk(clk),
        .rst(rst),
        .req(compute_req),
        .ready(compute_ready),
        .done(compute_done),
        .weights_packed(weights_q),
        .activations_packed(activations_q),
        .accumulators_packed(compute_result)
    );

    always @* begin
        rd_req = 12'd0;
        rd_addr = 108'd0;
        if (state == S_READ_ISSUE && tile_mask_q[tile_index_q]) begin
            // Compute read client 0: Bank 0 weights and Bank 1 activations.
            rd_req[0] = 1'b1;
            rd_req[3] = 1'b1;
            rd_addr[0 +: 9] =
                weight_base_row_q + ({3'd0,k_index_q,2'b00} + tile_index_q);
            rd_addr[27 +: 9] =
                activation_base_row_q + (k_index_q[5:0] << 2) + tile_index_q;
        end

        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if (state == S_WRITE_RESULT) begin
            // Bank 1, DMA/Weight-Load write client 1.
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = result_base_row_q + result_index_q;
            wr_data[96 +: 32] = {
                {12{accum_q[result_index_q*20 + 19]}},
                accum_q[result_index_q*20 +: 20]
            };
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            weight_base_row_q <= 0;
            activation_base_row_q <= 0;
            result_base_row_q <= 0;
            k_length_q <= 0;
            k_index_q <= 0;
            tile_index_q <= 0;
            tile_mask_q <= 0;
            accum_q <= 0;
            weights_q <= 0;
            activations_q <= 0;
            result_index_q <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                S_IDLE: begin
                    if (cmd_valid) begin
                        completed_units <= 0;
                        if ((descriptor[7:0] != 8'h02) ||
                            (descriptor[15:8] != 8'd2) ||
                            (descriptor[35:20] == 0) ||
                            (descriptor[35:20] > 36) ||
                            (descriptor[43:36] != 0) ||
                            (descriptor[44] != 0) ||
                            (descriptor[63:61] != 0) ||
                            (descriptor[19:16] == 0) ||
                            (descriptor[127:126] != 2'b00) ||
                            (descriptor[191:190] != 2'b00) ||
                            (descriptor[255:254] != 2'b00) ||
                            (descriptor[319:256] != 64'd0) ||
                            (descriptor[65:64] != 0) ||
                            (descriptor[129:128] != 0) ||
                            (descriptor[193:192] != 0) ||
                            (descriptor[125:64] >= 576) ||
                            (weight_end > 63'd576) ||
                            (descriptor[189:128] < 2048) ||
                            (activation_end > 63'd4096) ||
                            (descriptor[253:192] < 2048) ||
                            (result_end > 63'd4096) ||
                            ((descriptor[189:128] < result_end) &&
                             (descriptor[253:192] < activation_end))) begin
                            error <= 1'b1;
                            state <= S_IDLE;
                        end else begin
                            weight_base_row_q <= descriptor[125:64] >> 2;
                            activation_base_row_q <= descriptor[189:128] >> 2;
                            result_base_row_q <= descriptor[253:192] >> 2;
                            k_length_q <= descriptor[35:20];
                            tile_mask_q <= descriptor[19:16];
                            k_index_q <= 0;
                            tile_index_q <= 0;
                            accum_q <= 0;
                            weights_q <= 0;
                            activations_q <= 0;
                            state <= S_READ_ISSUE;
                        end
                    end
                end

                S_READ_ISSUE: begin
                    if (!tile_mask_q[tile_index_q]) begin
                        weights_q[tile_index_q*32 +: 32] <= 32'd0;
                        activations_q[tile_index_q*32 +: 32] <= 32'd0;
                        if (tile_index_q == 2'd3)
                            state <= S_COMPUTE_ISSUE;
                        else
                            tile_index_q <= tile_index_q + 1'b1;
                    end else if (rd_grant[0] && rd_grant[3]) begin
                        state <= S_READ_WAIT;
                    end
                end

                S_READ_WAIT: begin
                    // Synchronous SRAM read data is valid after the grant edge.
                    weights_q[tile_index_q*32 +: 32] <= rd_client_data[0 +: 32];
                    activations_q[tile_index_q*32 +: 32] <= rd_client_data[96 +: 32];
                    if (tile_index_q == 2'd3)
                        state <= S_COMPUTE_ISSUE;
                    else begin
                        tile_index_q <= tile_index_q + 1'b1;
                        state <= S_READ_ISSUE;
                    end
                end

                S_COMPUTE_ISSUE: begin
                    if (compute_ready)
                        state <= S_COMPUTE_WAIT;
                end

                S_COMPUTE_WAIT: begin
                    if (compute_done) begin
                        range_bad = 1'b0;
                        for (tile = 0; tile < 4; tile = tile + 1) begin
                            if (tile_mask_q[tile]) begin
                                sum_tmp = $signed(accum_q[tile*20 +: 20]) +
                                          $signed(compute_result[tile*20 +: 20]);
                                if ((sum_tmp > 21'sd524287) ||
                                    (sum_tmp < -21'sd524288))
                                    range_bad = 1'b1;
                                else
                                    accum_q[tile*20 +: 20] <= sum_tmp[19:0];
                            end
                        end
                        if (range_bad) begin
                            error <= 1'b1;
                            state <= S_IDLE;
                        end else begin
                            completed_units <= k_index_q + 1'b1;
                            if (k_index_q == k_length_q - 1'b1) begin
                                result_index_q <= 0;
                                state <= S_WRITE_RESULT;
                            end else begin
                                k_index_q <= k_index_q + 1'b1;
                                tile_index_q <= 0;
                                weights_q <= 0;
                                activations_q <= 0;
                                state <= S_READ_ISSUE;
                            end
                        end
                    end
                end

                S_WRITE_RESULT: begin
                    if (wr_grant[3]) begin
                        if (result_index_q == 2'd3) begin
                            done <= 1'b1;
                            state <= S_IDLE;
                        end else begin
                            result_index_q <= result_index_q + 1'b1;
                        end
                    end
                end

                default: begin
                    error <= 1'b1;
                    state <= S_IDLE;
                end
            endcase
        end
    end
endmodule
