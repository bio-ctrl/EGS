// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11 — four-bank 8-KiB logical SRAM with independent per-bank
// round-robin read and write arbitration.
// Write clients: 0=KV append, 1=DMA/Weight Load.
// Read clients: 0=compute, 1=KV prefix, 2=DMA status/output.
// Each bank has one synchronous read and one synchronous write port.
// Requesters must hold request, address and write data stable until grant.
module orcus_v2_sram_kv (
    input  wire         clk,
    input  wire         rst,
    input  wire [7:0]   wr_req,
    input  wire [71:0]  wr_addr,
    input  wire [255:0] wr_data,
    output reg  [7:0]   wr_grant,
    input  wire [11:0]  rd_req,
    input  wire [107:0] rd_addr,
    output reg  [11:0]  rd_grant,
    output wire [383:0] rd_client_data,
    output wire [3:0]   collision_fault,
    output wire [11:0]  fault_client_id,
    output wire [71:0]  fault_address_bus
);
    genvar bank;
    generate
        for (bank = 0; bank < 4; bank = bank + 1) begin : g_bank
            (* ram_style = "block" *) reg [31:0] mem [0:511];
            reg [31:0] client_data [0:2];

            // Pointer names identify the first client examined next.
            reg       wr_rr;
            reg [1:0] rd_rr;

            reg [1:0] wr_candidate;
            reg [2:0] rd_candidate;
            reg [8:0] wr_candidate_addr;
            reg [8:0] rd_candidate_addr;
            reg       wr_valid;
            reg       rd_valid;
            reg       bank_collision;

            always @* begin
                wr_candidate = 2'b00;
                rd_candidate = 3'b000;
                wr_candidate_addr = 9'd0;
                rd_candidate_addr = 9'd0;
                wr_valid = 1'b0;
                rd_valid = 1'b0;
                bank_collision = 1'b0;

                // Two-client write round robin. The pointer changes only
                // after a successful grant, not merely after observing req.
                if (!wr_rr) begin
                    if (wr_req[bank*2]) begin
                        wr_candidate[0] = 1'b1;
                        wr_candidate_addr = wr_addr[(bank*2)*9 +: 9];
                    end else if (wr_req[bank*2+1]) begin
                        wr_candidate[1] = 1'b1;
                        wr_candidate_addr = wr_addr[(bank*2+1)*9 +: 9];
                    end
                end else begin
                    if (wr_req[bank*2+1]) begin
                        wr_candidate[1] = 1'b1;
                        wr_candidate_addr = wr_addr[(bank*2+1)*9 +: 9];
                    end else if (wr_req[bank*2]) begin
                        wr_candidate[0] = 1'b1;
                        wr_candidate_addr = wr_addr[(bank*2)*9 +: 9];
                    end
                end
                wr_valid = |wr_candidate;

                // Three-client read round robin, independently per bank.
                case (rd_rr)
                    2'd0: begin
                        if (rd_req[bank*3]) begin
                            rd_candidate[0] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3)*9 +: 9];
                        end else if (rd_req[bank*3+1]) begin
                            rd_candidate[1] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+1)*9 +: 9];
                        end else if (rd_req[bank*3+2]) begin
                            rd_candidate[2] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+2)*9 +: 9];
                        end
                    end
                    2'd1: begin
                        if (rd_req[bank*3+1]) begin
                            rd_candidate[1] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+1)*9 +: 9];
                        end else if (rd_req[bank*3+2]) begin
                            rd_candidate[2] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+2)*9 +: 9];
                        end else if (rd_req[bank*3]) begin
                            rd_candidate[0] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3)*9 +: 9];
                        end
                    end
                    default: begin
                        if (rd_req[bank*3+2]) begin
                            rd_candidate[2] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+2)*9 +: 9];
                        end else if (rd_req[bank*3]) begin
                            rd_candidate[0] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3)*9 +: 9];
                        end else if (rd_req[bank*3+1]) begin
                            rd_candidate[1] = 1'b1;
                            rd_candidate_addr = rd_addr[(bank*3+1)*9 +: 9];
                        end
                    end
                endcase
                rd_valid = |rd_candidate;

                // Fail closed on a selected same-bank/same-word 1R1W
                // collision. The fault is combinational and is sampled by
                // the sequencer at the next rising edge.
                bank_collision = wr_valid && rd_valid &&
                                 (wr_candidate_addr == rd_candidate_addr);

                wr_grant[bank*2 +: 2] =
                    bank_collision ? 2'b00 : wr_candidate;
                rd_grant[bank*3 +: 3] =
                    bank_collision ? 3'b000 : rd_candidate;
            end

            assign collision_fault[bank] = bank_collision;
            assign fault_client_id[bank*3 +: 3] = bank_collision ? {wr_candidate[1], (rd_candidate[2] ? 2'd2 : rd_candidate[1] ? 2'd1 : 2'd0)} : 3'd0;
            assign fault_address_bus[bank*18 +: 9] = bank_collision ? rd_candidate_addr : 9'd0;
            assign fault_address_bus[bank*18+9 +: 9] = bank_collision ? wr_candidate_addr : 9'd0;

            // Reset affects arbitration state only. SRAM contents are never
            // reset, preserving block-RAM inference and stored data.
            always @(posedge clk) begin
                if (rst) begin
                    wr_rr <= 1'b0;
                    rd_rr <= 2'd0;
                end else begin
                    if (wr_grant[bank*2]) begin
                        mem[wr_addr[(bank*2)*9 +: 9]] <=
                            wr_data[(bank*2)*32 +: 32];
                        wr_rr <= 1'b1;
                    end else if (wr_grant[bank*2+1]) begin
                        mem[wr_addr[(bank*2+1)*9 +: 9]] <=
                            wr_data[(bank*2+1)*32 +: 32];
                        wr_rr <= 1'b0;
                    end

                    if (rd_grant[bank*3]) begin
                        client_data[0] <= mem[rd_addr[(bank*3)*9 +: 9]];
                        rd_rr <= 2'd1;
                    end else if (rd_grant[bank*3+1]) begin
                        client_data[1] <= mem[rd_addr[(bank*3+1)*9 +: 9]];
                        rd_rr <= 2'd2;
                    end else if (rd_grant[bank*3+2]) begin
                        client_data[2] <= mem[rd_addr[(bank*3+2)*9 +: 9]];
                        rd_rr <= 2'd0;
                    end
                end
            end

            assign rd_client_data[(bank*3)*32 +: 32] = client_data[0];
            assign rd_client_data[(bank*3+1)*32 +: 32] = client_data[1];
            assign rd_client_data[(bank*3+2)*32 +: 32] = client_data[2];
        end
    endgenerate
endmodule


// M11.1 KV controller: one in-flight append and one in-flight prefix-read request.
// Token-valid metadata and abort/invalidation semantics are specified separately
// in the M11 interface contract; this module revision does not yet implement them.
module orcus_v2_kv_append_prefix (
    input  wire         clk,
    input  wire         rst,
    input  wire         append_valid,
    output wire         append_ready,
    input  wire [7:0]   append_token_index,
    input  wire         abort_append,
    input  wire         invalidate_token,
    input  wire [7:0]   invalidate_token_index,
    input  wire [63:0]  append_k_data,
    input  wire [63:0]  append_v_data,
    output reg          append_done,
    input  wire         prefix_req_valid,
    output wire         prefix_req_ready,
    input  wire [7:0]   prefix_token_index,
    input  wire         prefix_half,
    output reg          prefix_out_valid,
    output reg  [31:0]  prefix_k_word,
    output reg  [31:0]  prefix_v_word,
    output reg  [7:0]   wr_req,
    output reg  [71:0]  wr_addr,
    output reg  [255:0] wr_data,
    input  wire [7:0]   wr_grant,
    output reg  [11:0]  rd_req,
    output reg  [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data
);
    localparam APP_IDLE = 2'd0, APP_BEAT0 = 2'd1, APP_BEAT1 = 2'd2;
    reg [1:0] append_state;
    reg [7:0] append_index_q;
    reg [63:0] k_data_q, v_data_q;
    reg [255:0] token_valid;

    reg prefix_active;
    reg [7:0] prefix_index_q;
    reg prefix_half_q;
    reg k_issued, v_issued;
    reg k_capture_pending, v_capture_pending;
    reg k_captured, v_captured;

    wire append_active = (append_state != APP_IDLE);
    wire invalidate_active_token = invalidate_token && append_active && (invalidate_token_index == append_index_q);
    wire effective_abort = append_active && (abort_append || invalidate_active_token);
    wire prefix_token_invalidating = (invalidate_token && (invalidate_token_index == prefix_index_q)) || (append_valid && append_ready && (append_token_index == prefix_index_q)) || (effective_abort && (append_index_q == prefix_index_q));
    assign append_ready = (append_state == APP_IDLE) && !abort_append && !(invalidate_token && (invalidate_token_index == append_token_index));
    assign prefix_req_ready = !prefix_active && token_valid[prefix_token_index] && !(invalidate_token && (invalidate_token_index == prefix_token_index)) && !(append_valid && append_ready && (append_token_index == prefix_token_index));

    always @* begin
        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if (!effective_abort && (append_state == APP_BEAT0 || append_state == APP_BEAT1)) begin
            wr_req[4] = 1'b1;
            wr_req[6] = 1'b1;
            wr_addr[36 +: 9] = {append_index_q, 1'b0} + (append_state == APP_BEAT1);
            wr_addr[54 +: 9] = {append_index_q, 1'b0} + (append_state == APP_BEAT1);
            wr_data[128 +: 32] = append_state == APP_BEAT0 ? k_data_q[31:0] : k_data_q[63:32];
            wr_data[192 +: 32] = append_state == APP_BEAT0 ? v_data_q[31:0] : v_data_q[63:32];
        end

        rd_req = 12'd0;
        rd_addr = 108'd0;
        if (prefix_active && token_valid[prefix_index_q] && !prefix_token_invalidating && !k_issued) begin
            rd_req[7] = 1'b1;
            rd_addr[63 +: 9] = {prefix_index_q, 1'b0} + prefix_half_q;
        end
        if (prefix_active && token_valid[prefix_index_q] && !prefix_token_invalidating && !v_issued) begin
            rd_req[10] = 1'b1;
            rd_addr[90 +: 9] = {prefix_index_q, 1'b0} + prefix_half_q;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            append_state <= APP_IDLE;
            append_index_q <= 0;
            k_data_q <= 0;
            v_data_q <= 0;
            append_done <= 0;
            prefix_active <= 0;
            prefix_index_q <= 0;
            prefix_half_q <= 0;
            k_issued <= 0; v_issued <= 0;
            k_capture_pending <= 0; v_capture_pending <= 0;
            k_captured <= 0; v_captured <= 0;
            prefix_out_valid <= 0;
            prefix_k_word <= 0; prefix_v_word <= 0;
            token_valid <= 256'd0;
        end else begin
            append_done <= 0;
            prefix_out_valid <= 0;

            if (invalidate_token)
                token_valid[invalidate_token_index] <= 1'b0;

            if (effective_abort) begin
                token_valid[append_index_q] <= 1'b0;
                append_state <= APP_IDLE;
                append_done <= 1'b0;
            end else if (append_valid && append_ready) begin
                append_index_q <= append_token_index;
                k_data_q <= append_k_data;
                v_data_q <= append_v_data;
                token_valid[append_token_index] <= 1'b0;
                append_state <= APP_BEAT0;
            end else if (append_state == APP_BEAT0 && wr_grant[4] && wr_grant[6]) begin
                append_state <= APP_BEAT1;
            end else if (append_state == APP_BEAT1 && wr_grant[4] && wr_grant[6]) begin
                append_state <= APP_IDLE;
                append_done <= 1'b1;
                token_valid[append_index_q] <= 1'b1;
            end

            if (prefix_req_valid && prefix_req_ready) begin
                prefix_active <= 1'b1;
                prefix_index_q <= prefix_token_index;
                prefix_half_q <= prefix_half;
                k_issued <= 1'b0; v_issued <= 1'b0;
                k_capture_pending <= 1'b0; v_capture_pending <= 1'b0;
                k_captured <= 1'b0; v_captured <= 1'b0;
            end

            if (prefix_active && prefix_token_invalidating) begin
                prefix_active <= 1'b0;
                k_issued <= 1'b0; v_issued <= 1'b0;
                k_capture_pending <= 1'b0; v_capture_pending <= 1'b0;
                k_captured <= 1'b0; v_captured <= 1'b0;
            end else begin
                if (prefix_active && token_valid[prefix_index_q] &&
                    !k_issued && rd_grant[7]) begin
                    k_issued <= 1'b1;
                    k_capture_pending <= 1'b1;
                end
                if (prefix_active && token_valid[prefix_index_q] &&
                    !v_issued && rd_grant[10]) begin
                    v_issued <= 1'b1;
                    v_capture_pending <= 1'b1;
                end

                if (k_capture_pending) begin
                    prefix_k_word <= rd_client_data[224 +: 32];
                    k_capture_pending <= 1'b0;
                    k_captured <= 1'b1;
                end
                if (v_capture_pending) begin
                    prefix_v_word <= rd_client_data[320 +: 32];
                    v_capture_pending <= 1'b0;
                    v_captured <= 1'b1;
                end
                if (prefix_active && token_valid[prefix_index_q] &&
                    k_captured && v_captured) begin
                    prefix_active <= 1'b0;
                    prefix_out_valid <= 1'b1;
                end
            end
        end
    end
endmodule
