// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.1 — four-bank 8-KiB SRAM with fixed-priority multi-client arbitration.
// M11.0 contract: writes KV append > DMA descriptor load;
// reads compute operand fetch > KV prefix read > DMA status/output.
// Each bank has one synchronous read and one synchronous write port.
// Requesters hold request/address/data stable until their grant is observed.
module orcus_v2_sram_kv (
    input  wire         clk,
    input  wire [7:0]   wr_req,       // [bank*2+0]=KV append, [bank*2+1]=DMA load
    input  wire [71:0]  wr_addr,      // eight packed 9-bit bank-local addresses
    input  wire [255:0] wr_data,      // eight packed 32-bit write words
    output reg  [7:0]   wr_grant,
    input  wire [11:0]  rd_req,       // [bank*3+0]=compute, +1=KV prefix, +2=DMA status
    input  wire [107:0] rd_addr,      // twelve packed 9-bit bank-local addresses
    output reg  [11:0]  rd_grant,
    output wire [383:0] rd_client_data
);
    genvar bank;
    generate
        for (bank = 0; bank < 4; bank = bank + 1) begin : g_bank
            (* ram_style = "block" *) reg [31:0] mem [0:511];
            reg [31:0] client_data [0:2];
            reg [1:0] selected_wr;
            reg [2:0] selected_rd;
            reg [8:0] selected_wr_addr;
            reg [8:0] selected_rd_addr;
            reg raw_wr_valid, raw_rd_valid;
            reg [8:0] raw_wr_addr, raw_rd_addr;

            always @* begin
                selected_wr = 2'b00;
                selected_rd = 3'b000;
                selected_wr_addr = 9'd0;
                selected_rd_addr = 9'd0;
                raw_wr_valid = 1'b0; raw_rd_valid = 1'b0;
                raw_wr_addr = 9'd0; raw_rd_addr = 9'd0;

                // Fixed write priority: KV append (client 0) > DMA load (client 1).
                if (wr_req[bank*2]) begin
                    selected_wr[0] = 1'b1;
                    selected_wr_addr = wr_addr[(bank*2)*9 +: 9];
                end else if (wr_req[bank*2+1]) begin
                    selected_wr[1] = 1'b1;
                    selected_wr_addr = wr_addr[(bank*2+1)*9 +: 9];
                end

                raw_wr_valid = (selected_wr != 0); raw_wr_addr = selected_wr_addr;

                // Fixed read priority: compute (0) > KV prefix (1) > DMA status (2).
                if (rd_req[bank*3]) begin
                    selected_rd[0] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3)*9 +: 9];
                end else if (rd_req[bank*3+1]) begin
                    selected_rd[1] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3+1)*9 +: 9];
                end else if (rd_req[bank*3+2]) begin
                    selected_rd[2] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3+2)*9 +: 9];
                end

                raw_rd_valid = (selected_rd != 0); raw_rd_addr = selected_rd_addr;

                // A same-bank, same-word 1R1W collision is prohibited. Fail closed:
                // neither port grants, and the simulation assertion below terminates.
                if (selected_wr != 0 && selected_rd != 0 &&
                    selected_wr_addr == selected_rd_addr) begin
                    selected_wr = 2'b00;
                    selected_rd = 3'b000;
                end
            end

            always @* begin
                wr_grant[bank*2 +: 2] = selected_wr;
                rd_grant[bank*3 +: 3] = selected_rd;
            end

            always @(posedge clk) begin
                if (selected_wr[0])
                    mem[wr_addr[(bank*2)*9 +: 9]] <= wr_data[(bank*2)*32 +: 32];
                else if (selected_wr[1])
                    mem[wr_addr[(bank*2+1)*9 +: 9]] <= wr_data[(bank*2+1)*32 +: 32];

                if (selected_rd[0])
                    client_data[0] <= mem[rd_addr[(bank*3)*9 +: 9]];
                else if (selected_rd[1])
                    client_data[1] <= mem[rd_addr[(bank*3+1)*9 +: 9]];
                else if (selected_rd[2])
                    client_data[2] <= mem[rd_addr[(bank*3+2)*9 +: 9]];
            end

`ifndef SYNTHESIS
            always @(posedge clk) begin
                if (raw_wr_valid && raw_rd_valid && raw_wr_addr == raw_rd_addr)
                    $fatal(1, "ORCUS v2 SRAM same-address read/write collision prohibited bank=%0d", bank);
            end
`endif

            assign rd_client_data[(bank*3)*32 +: 32] = client_data[0];
            assign rd_client_data[(bank*3+1)*32 +: 32] = client_data[1];
            assign rd_client_data[(bank*3+2)*32 +: 32] = client_data[2];
        end
    endgenerate
endmodule


// M11.1 KV controller: one in-flight append and one in-flight prefix-read request.
// Each token stores two 32-bit words in the K plane (bank 2) and two in the V
// plane (bank 3). The controller uses two write beats and a synchronous read
// request/return pipeline. Request slots are bounded to one operation per direction.
module orcus_v2_kv_append_prefix (
    input  wire         clk,
    input  wire         rst,
    input  wire         append_valid,
    output wire         append_ready,
    input  wire [7:0]   append_token_index,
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

    reg prefix_active;
    reg [7:0] prefix_index_q;
    reg prefix_half_q;
    reg k_issued, v_issued;
    reg k_capture_pending, v_capture_pending;
    reg k_captured, v_captured;

    assign append_ready = (append_state == APP_IDLE);
    assign prefix_req_ready = !prefix_active;

    always @* begin
        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if (append_state == APP_BEAT0 || append_state == APP_BEAT1) begin
            wr_req[4] = 1'b1; // bank 2, KV append
            wr_req[6] = 1'b1; // bank 3, KV append
            wr_addr[36 +: 9] = {append_index_q, 1'b0} + (append_state == APP_BEAT1);
            wr_addr[54 +: 9] = {append_index_q, 1'b0} + (append_state == APP_BEAT1);
            wr_data[128 +: 32] = append_state == APP_BEAT0 ? k_data_q[31:0] : k_data_q[63:32];
            wr_data[192 +: 32] = append_state == APP_BEAT0 ? v_data_q[31:0] : v_data_q[63:32];
        end

        rd_req = 12'd0;
        rd_addr = 108'd0;
        if (prefix_active && !k_issued) begin
            rd_req[7] = 1'b1; // bank 2, KV prefix read
            rd_addr[63 +: 9] = {prefix_index_q, 1'b0} + prefix_half_q;
        end
        if (prefix_active && !v_issued) begin
            rd_req[10] = 1'b1; // bank 3, KV prefix read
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
        end else begin
            append_done <= 0;
            prefix_out_valid <= 0;

            if (append_valid && append_ready) begin
                append_index_q <= append_token_index;
                k_data_q <= append_k_data;
                v_data_q <= append_v_data;
                append_state <= APP_BEAT0;
            end else if (append_state == APP_BEAT0 && wr_grant[4] && wr_grant[6]) begin
                append_state <= APP_BEAT1;
            end else if (append_state == APP_BEAT1 && wr_grant[4] && wr_grant[6]) begin
                append_state <= APP_IDLE;
                append_done <= 1;
            end

            if (prefix_req_valid && prefix_req_ready) begin
                prefix_active <= 1;
                prefix_index_q <= prefix_token_index;
                prefix_half_q <= prefix_half;
                k_issued <= 0; v_issued <= 0;
                k_capture_pending <= 0; v_capture_pending <= 0;
                k_captured <= 0; v_captured <= 0;
            end

            if (prefix_active && !k_issued && rd_grant[7]) begin
                k_issued <= 1;
                k_capture_pending <= 1;
            end
            if (prefix_active && !v_issued && rd_grant[10]) begin
                v_issued <= 1;
                v_capture_pending <= 1;
            end

            // SRAM client data registers update on the grant edge; capture them
            // on the following edge so this controller sees the new registered data.
            if (k_capture_pending) begin
                prefix_k_word <= rd_client_data[224 +: 32];
                k_capture_pending <= 0;
                k_captured <= 1;
            end
            if (v_capture_pending) begin
                prefix_v_word <= rd_client_data[320 +: 32];
                v_capture_pending <= 0;
                v_captured <= 1;
            end
            if (prefix_active && k_captured && v_captured) begin
                prefix_active <= 0;
                prefix_out_valid <= 1;
            end
        end
    end
endmodule
