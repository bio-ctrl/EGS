// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — local Bank-1 KV append/prefix adapter.
// Host never supplies or receives KV words: append sources and prefix destinations
// are Bank-1 SRAM spans; the KV controller owns Bank-2/Bank-3 cache transactions.
module orcus_v2_kv_engine (
    input  wire         clk,
    input  wire         rst,
    input  wire         append_valid,
    output wire         append_ready,
    input  wire         prefix_valid,
    output wire         prefix_ready,
    input  wire [319:0] descriptor,
    input  wire [3:0]   collision_fault,
    output reg          append_done,
    output reg          prefix_done,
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
    input  wire         vrow_lock_pending,
    input  wire         krow_lock_pending,
    input  wire [7:0]   krow_base_index,
    input  wire [8:0]   krow_count,
    output wire         krow_range_valid,
    input  wire [7:0]   vrow_base_index,
    input  wire [8:0]   vrow_count,
    output wire         vrow_range_valid
);
    localparam [3:0] ST_IDLE       = 4'd0;
    localparam [3:0] ST_K0_REQ     = 4'd1;
    localparam [3:0] ST_K0_CAP     = 4'd2;
    localparam [3:0] ST_K1_REQ     = 4'd3;
    localparam [3:0] ST_K1_CAP     = 4'd4;
    localparam [3:0] ST_V0_REQ     = 4'd5;
    localparam [3:0] ST_V0_CAP     = 4'd6;
    localparam [3:0] ST_V1_REQ     = 4'd7;
    localparam [3:0] ST_V1_CAP     = 4'd8;
    localparam [3:0] ST_APPEND     = 4'd9;
    localparam [3:0] ST_APPEND_WAIT= 4'd10;
    localparam [3:0] ST_PREFIX_WAIT= 4'd11;
    localparam [3:0] ST_PREFIX_K   = 4'd12;
    localparam [3:0] ST_PREFIX_V   = 4'd13;

    reg [3:0] state;
    reg [8:0] source_k_row_q, source_v_row_q;
    reg [8:0] dest_k_row_q, dest_v_row_q;
    reg [7:0] token_index_q;
    reg prefix_half_q;
    reg [63:0] append_k_q, append_v_q;
    reg [31:0] prefix_k_q, prefix_v_q;

    wire ctrl_append_ready, ctrl_prefix_ready;
    wire ctrl_krow_range_valid;
    wire ctrl_append_done, ctrl_prefix_valid;
    wire [31:0] ctrl_prefix_k, ctrl_prefix_v;
    wire [7:0] ctrl_wr_req;
    wire [71:0] ctrl_wr_addr;
    wire [255:0] ctrl_wr_data;
    wire [11:0] ctrl_rd_req;
    wire [107:0] ctrl_rd_addr;

    wire append_active = (state != ST_IDLE) && (state != ST_PREFIX_WAIT) &&
                         (state != ST_PREFIX_K) && (state != ST_PREFIX_V);
    reg collision_abort_q;
    wire abort_append = collision_abort_q && append_active;

    assign append_ready = (state == ST_IDLE) && ctrl_append_ready;
    assign krow_range_valid = ctrl_krow_range_valid;
    assign prefix_ready = (state == ST_IDLE) && ctrl_prefix_ready;

    orcus_v2_kv_append_prefix controller (
        .clk(clk), .rst(rst),
        .append_valid(state == ST_APPEND), .append_ready(ctrl_append_ready),
        .append_token_index(token_index_q), .abort_append(abort_append),
        .vrow_lock_pending(vrow_lock_pending),
        .krow_lock_pending(krow_lock_pending),
        .krow_base_index(krow_base_index), .krow_count(krow_count),
        .krow_range_valid(ctrl_krow_range_valid),
        .vrow_base_index(vrow_base_index), .vrow_count(vrow_count),
        .vrow_range_valid(vrow_range_valid),
        .invalidate_token(abort_append), .invalidate_token_index(token_index_q),
        .append_k_data(append_k_q), .append_v_data(append_v_q),
        .append_done(ctrl_append_done),
        .prefix_req_valid(prefix_valid && prefix_ready),
        .prefix_req_ready(ctrl_prefix_ready),
        .prefix_token_index(descriptor[43:36]), .prefix_half(descriptor[44]),
        .prefix_out_valid(ctrl_prefix_valid),
        .prefix_k_word(ctrl_prefix_k), .prefix_v_word(ctrl_prefix_v),
        .wr_req(ctrl_wr_req), .wr_addr(ctrl_wr_addr), .wr_data(ctrl_wr_data),
        .wr_grant(wr_grant), .rd_req(ctrl_rd_req), .rd_addr(ctrl_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data)
    );

    always @* begin
        rd_req = ctrl_rd_req;
        rd_addr = ctrl_rd_addr;
        if ((state == ST_K0_REQ) || (state == ST_K1_REQ) ||
            (state == ST_V0_REQ) || (state == ST_V1_REQ)) begin
            rd_req[5] = 1'b1;
            case (state)
                ST_K0_REQ: rd_addr[45 +: 9] = source_k_row_q;
                ST_K1_REQ: rd_addr[45 +: 9] = source_k_row_q + 1'b1;
                ST_V0_REQ: rd_addr[45 +: 9] = source_v_row_q;
                ST_V1_REQ: rd_addr[45 +: 9] = source_v_row_q + 1'b1;
                default: ;
            endcase
        end

        wr_req = ctrl_wr_req;
        wr_addr = ctrl_wr_addr;
        wr_data = ctrl_wr_data;
        if (state == ST_PREFIX_K) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = dest_k_row_q;
            wr_data[96 +: 32] = prefix_k_q;
        end else if (state == ST_PREFIX_V) begin
            wr_req[3] = 1'b1;
            wr_addr[27 +: 9] = dest_v_row_q;
            wr_data[96 +: 32] = prefix_v_q;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            collision_abort_q <= 1'b0;
            state <= ST_IDLE;
            source_k_row_q <= 0;
            source_v_row_q <= 0;
            dest_k_row_q <= 0;
            dest_v_row_q <= 0;
            token_index_q <= 0;
            prefix_half_q <= 0;
            append_k_q <= 0;
            append_v_q <= 0;
            prefix_k_q <= 0;
            prefix_v_q <= 0;
            append_done <= 0;
            prefix_done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            collision_abort_q <= (|collision_fault) && append_active;
            append_done <= 0;
            prefix_done <= 0;
            error <= 0;

            if (abort_append) begin
                state <= ST_IDLE;
                error <= 1;
            end else case (state)
                ST_IDLE: begin
                    if (append_valid && append_ready) begin
                        token_index_q <= descriptor[43:36];
                        source_k_row_q <= (descriptor[125:64] - 64'd2048) >> 2;
                        source_v_row_q <= (descriptor[189:128] - 64'd2048) >> 2;
                        append_k_q <= 0;
                        append_v_q <= 0;
                        completed_units <= 0;
                        state <= ST_K0_REQ;
                    end else if (prefix_valid && prefix_ready) begin
                        dest_k_row_q <= (descriptor[125:64] - 64'd2048) >> 2;
                        dest_v_row_q <= (descriptor[189:128] - 64'd2048) >> 2;
                        prefix_half_q <= descriptor[44];
                        completed_units <= 0;
                        state <= ST_PREFIX_WAIT;
                    end
                end

                ST_K0_REQ: if (rd_grant[5]) state <= ST_K0_CAP;
                ST_K0_CAP: begin
                    append_k_q[31:0] <= rd_client_data[160 +: 32];
                    state <= ST_K1_REQ;
                end
                ST_K1_REQ: if (rd_grant[5]) state <= ST_K1_CAP;
                ST_K1_CAP: begin
                    append_k_q[63:32] <= rd_client_data[160 +: 32];
                    state <= ST_V0_REQ;
                end
                ST_V0_REQ: if (rd_grant[5]) state <= ST_V0_CAP;
                ST_V0_CAP: begin
                    append_v_q[31:0] <= rd_client_data[160 +: 32];
                    state <= ST_V1_REQ;
                end
                ST_V1_REQ: if (rd_grant[5]) state <= ST_V1_CAP;
                ST_V1_CAP: begin
                    append_v_q[63:32] <= rd_client_data[160 +: 32];
                    state <= ST_APPEND;
                end
                ST_APPEND: state <= ST_APPEND_WAIT;
                ST_APPEND_WAIT: begin
                    if (abort_append) begin
                        error <= 1;
                        state <= ST_IDLE;
                    end else if (ctrl_append_done) begin
                        completed_units <= 16'd2;
                        append_done <= 1;
                        state <= ST_IDLE;
                    end
                end
                ST_PREFIX_WAIT: begin
                    if (ctrl_prefix_valid) begin
                        prefix_k_q <= ctrl_prefix_k;
                        prefix_v_q <= ctrl_prefix_v;
                        state <= ST_PREFIX_K;
                    end
                end
                ST_PREFIX_K: if (wr_grant[3]) state <= ST_PREFIX_V;
                ST_PREFIX_V: begin
                    if (wr_grant[3]) begin
                        completed_units <= 16'd1;
                        prefix_done <= 1;
                        state <= ST_IDLE;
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
