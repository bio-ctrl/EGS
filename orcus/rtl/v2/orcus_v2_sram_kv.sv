// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11 — four-bank 8-KiB logical SRAM with independent per-bank
// round-robin read and write arbitration.
// Write clients: 0=KV append, 1=DMA/Weight Load.
// Legacy read clients: 0=compute, 1=KV prefix, 2=DMA status/output.
// Bank 3 additionally exposes a reserved atomic 64-bit V-row read path.
// Requesters hold request/address/data stable until grant.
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
    input  wire         krow_lock_req,
    output wire         krow_lock_grant,
    input  wire         krow_lock_release,
    input  wire         krow_req,
    input  wire [7:0]   krow_index,
    output wire         krow_ready,
    output wire         krow_valid,
    output wire [63:0]  krow_data,
    input  wire         vrow_lock_req,
    output wire         vrow_lock_grant,
    input  wire         vrow_lock_release,
    input  wire         vrow_req,
    input  wire [7:0]   vrow_index,
    output wire         vrow_ready,
    output wire         vrow_valid,
    output wire [63:0]  vrow_data,
    output wire [3:0]   collision_fault,
    output wire [11:0]  fault_client_id,
    output wire [71:0]  fault_address_bus
);
    genvar bank;
    generate
        for (bank = 0; bank < 2; bank = bank + 1) begin : g_legacy_bank
            (* ram_style = "block" *) reg [31:0] mem [0:511];
            reg [31:0] client_data [0:2];
            reg wr_rr;
            reg [1:0] rd_rr;
            reg [1:0] wr_candidate;
            reg [2:0] rd_candidate;
            reg [8:0] wr_candidate_addr, rd_candidate_addr;
            reg wr_valid, rd_valid, bank_collision;

            always @* begin
                wr_candidate = 2'b00;
                rd_candidate = 3'b000;
                wr_candidate_addr = 9'd0;
                rd_candidate_addr = 9'd0;
                wr_valid = 1'b0;
                rd_valid = 1'b0;
                bank_collision = 1'b0;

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
                bank_collision = wr_valid && rd_valid &&
                                 (wr_candidate_addr == rd_candidate_addr);
                wr_grant[bank*2 +: 2] = bank_collision ? 2'b00 : wr_candidate;
                rd_grant[bank*3 +: 3] = bank_collision ? 3'b000 : rd_candidate;
            end

            assign collision_fault[bank] = bank_collision;
            assign fault_client_id[bank*3 +: 3] = bank_collision ?
                {wr_candidate[1], (rd_candidate[2] ? 2'd2 :
                                  rd_candidate[1] ? 2'd1 : 2'd0)} : 3'd0;
            assign fault_address_bus[bank*18 +: 9] =
                bank_collision ? rd_candidate_addr : 9'd0;
            assign fault_address_bus[bank*18+9 +: 9] =
                bank_collision ? wr_candidate_addr : 9'd0;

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

    // Bank 2 is the K-cache plane. Its legacy 32-bit interface keeps the
    // existing client IDs and word numbering, while the reserved K-row port
    // reads both 32-bit lanes from one token index on the same clock edge.
    generate
        begin : g_bank2_krow
            (* ram_style = "block" *) reg [31:0] k_mem_low  [0:255];
            (* ram_style = "block" *) reg [31:0] k_mem_high [0:255];
            reg [31:0] k_client_hold [0:2];
            reg [31:0] k_mem_low_rd_q, k_mem_high_rd_q;
            reg [63:0] krow_hold_q;
            reg [1:0] k_read_owner_q;
            reg k_read_high_q;
            reg wr_rr;
            reg [1:0] rd_rr;
            reg krow_lock_active;
            reg [1:0] wr_candidate;
            reg [3:0] rd_candidate;
            reg [8:0] wr_candidate_addr, rd_candidate_addr;
            reg wr_valid, rd_valid, bank_collision;
            reg [1:0] rd_selected_id;
            reg krow_valid_q;
            wire krow_lock_grant_i;

            // One physical read address per 256x32 lane. Legacy reads select
            // the granted word index; an active row reservation selects the
            // row index and reads both lanes together. One array read
            // expression per lane permits ECP5 1R1W BRAM inference.
            wire [7:0] k_mem_rd_addr = krow_lock_active ?
                                      krow_index : rd_candidate_addr[8:1];
            wire krow_read_en = krow_lock_active && krow_req &&
                                krow_ready && !krow_lock_release;
            wire klegacy_read_en = !krow_lock_active && (|rd_grant[8:6]);
            wire k_mem_rd_en = krow_read_en || klegacy_read_en;
            wire k_mem_low_rd_en = krow_read_en || (klegacy_read_en && !rd_candidate_addr[0]);
            wire k_mem_high_rd_en = krow_read_en || (klegacy_read_en && rd_candidate_addr[0]);
            wire [31:0] k_mem_legacy_rd_q = k_read_high_q ?
                                            k_mem_high_rd_q : k_mem_low_rd_q;
            wire [31:0] k_client_data0 = (k_read_owner_q == 2'd0) ? k_mem_legacy_rd_q : k_client_hold[0];
            wire [31:0] k_client_data1 = (k_read_owner_q == 2'd1) ? k_mem_legacy_rd_q : k_client_hold[1];
            wire [31:0] k_client_data2 = (k_read_owner_q == 2'd2) ? k_mem_legacy_rd_q : k_client_hold[2];
            wire [63:0] krow_data_out = (k_read_owner_q == 2'd3) ?
                                        {k_mem_high_rd_q,k_mem_low_rd_q} : krow_hold_q;

            always @* begin
                wr_candidate = 2'b00;
                rd_candidate = 4'b0000;
                wr_candidate_addr = 9'd0;
                rd_candidate_addr = 9'd0;
                wr_valid = 1'b0;
                rd_valid = 1'b0;
                bank_collision = 1'b0;
                rd_selected_id = 2'd0;

                // A pending or active K-row reservation blocks new Bank-2
                // writes, preserving a stable committed-row snapshot.
                if (!krow_lock_req && !krow_lock_active) begin
                    if (!wr_rr) begin
                        if (wr_req[4]) begin
                            wr_candidate[0] = 1'b1;
                            wr_candidate_addr = wr_addr[36 +: 9];
                        end else if (wr_req[5]) begin
                            wr_candidate[1] = 1'b1;
                            wr_candidate_addr = wr_addr[45 +: 9];
                        end
                    end else begin
                        if (wr_req[5]) begin
                            wr_candidate[1] = 1'b1;
                            wr_candidate_addr = wr_addr[45 +: 9];
                        end else if (wr_req[4]) begin
                            wr_candidate[0] = 1'b1;
                            wr_candidate_addr = wr_addr[36 +: 9];
                        end
                    end
                end
                wr_valid = |wr_candidate;

                // Four-way round robin: legacy Bank-2 read clients 0..2
                // plus the dedicated atomic K-row reservation requester.
                if (!krow_lock_active) begin
                    case (rd_rr)
                        2'd0: begin
                            if (rd_req[6]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[54 +: 9]; end
                            else if (rd_req[7]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[63 +: 9]; end
                            else if (rd_req[8]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[72 +: 9]; end
                            else if (krow_lock_req) rd_candidate[3]=1'b1;
                        end
                        2'd1: begin
                            if (rd_req[7]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[63 +: 9]; end
                            else if (rd_req[8]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[72 +: 9]; end
                            else if (krow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[6]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[54 +: 9]; end
                        end
                        2'd2: begin
                            if (rd_req[8]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[72 +: 9]; end
                            else if (krow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[6]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[54 +: 9]; end
                            else if (rd_req[7]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[63 +: 9]; end
                        end
                        default: begin
                            if (krow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[6]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[54 +: 9]; end
                            else if (rd_req[7]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[63 +: 9]; end
                            else if (rd_req[8]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[72 +: 9]; end
                        end
                    endcase
                end
                rd_valid = |rd_candidate;
                if (rd_candidate[0]) rd_selected_id = 2'd0;
                else if (rd_candidate[1]) rd_selected_id = 2'd1;
                else if (rd_candidate[2]) rd_selected_id = 2'd2;
                else rd_selected_id = 2'd3;

                bank_collision = wr_valid && rd_valid &&
                                 !rd_candidate[3] &&
                                 (wr_candidate_addr == rd_candidate_addr);

                wr_grant[4 +: 2] = bank_collision ? 2'b00 : wr_candidate;
                rd_grant[6 +: 3] = (bank_collision || rd_candidate[3]) ?
                                   3'b000 : rd_candidate[2:0];
            end

            assign krow_lock_grant_i = !rst && !krow_lock_active &&
                                       krow_lock_req && rd_candidate[3];
            assign krow_lock_grant = krow_lock_grant_i;
            assign krow_ready = krow_lock_active && !rst;
            assign krow_valid = krow_valid_q;
            assign krow_data = krow_data_out;

            assign collision_fault[2] = bank_collision;
            assign fault_client_id[8:6] = bank_collision ?
                {wr_candidate[1], rd_selected_id} : 3'd0;
            assign fault_address_bus[36 +: 9] =
                bank_collision ? rd_candidate_addr : 9'd0;
            assign fault_address_bus[45 +: 9] =
                bank_collision ? wr_candidate_addr : 9'd0;

            always @(posedge clk) begin
                if (rst) begin
                    wr_rr <= 1'b0;
                    rd_rr <= 2'd0;
                    krow_lock_active <= 1'b0;
                    krow_valid_q <= 1'b0;
                    k_read_owner_q <= 2'd0;
                    k_read_high_q <= 1'b0;
                end else begin
                    krow_valid_q <= 1'b0;
                    if (k_mem_rd_en) begin
                        if (k_mem_low_rd_en) k_mem_low_rd_q <= k_mem_low[k_mem_rd_addr];
                        if (k_mem_high_rd_en) k_mem_high_rd_q <= k_mem_high[k_mem_rd_addr];
                        case (k_read_owner_q)
                            2'd0: k_client_hold[0] <= k_mem_legacy_rd_q;
                            2'd1: k_client_hold[1] <= k_mem_legacy_rd_q;
                            2'd2: k_client_hold[2] <= k_mem_legacy_rd_q;
                            default: krow_hold_q <= {k_mem_high_rd_q,k_mem_low_rd_q};
                        endcase
                        if (krow_read_en) k_read_owner_q <= 2'd3;
                        else if (rd_grant[6]) begin k_read_owner_q <= 2'd0; k_read_high_q <= rd_candidate_addr[0]; end
                        else if (rd_grant[7]) begin k_read_owner_q <= 2'd1; k_read_high_q <= rd_candidate_addr[0]; end
                        else if (rd_grant[8]) begin k_read_owner_q <= 2'd2; k_read_high_q <= rd_candidate_addr[0]; end
                    end
                    if (krow_lock_release && krow_lock_active) begin
                        krow_lock_active <= 1'b0;
                    end else if (krow_lock_grant_i) begin
                        krow_lock_active <= 1'b1;
                        rd_rr <= 2'd0;
                    end else if (krow_lock_active) begin
                        if (krow_req && krow_ready) begin
                            krow_valid_q <= 1'b1;
                        end
                    end else begin
                        if (wr_grant[4]) begin
                            if (wr_addr[36])
                                k_mem_high[wr_addr[44:37]] <= wr_data[128 +: 32];
                            else
                                k_mem_low[wr_addr[44:37]] <= wr_data[128 +: 32];
                            wr_rr <= 1'b1;
                        end else if (wr_grant[5]) begin
                            if (wr_addr[45])
                                k_mem_high[wr_addr[53:46]] <= wr_data[160 +: 32];
                            else
                                k_mem_low[wr_addr[53:46]] <= wr_data[160 +: 32];
                            wr_rr <= 1'b0;
                        end

                        if (rd_grant[6]) begin
                            rd_rr <= 2'd1;
                        end else if (rd_grant[7]) begin
                            rd_rr <= 2'd2;
                        end else if (rd_grant[8]) begin
                            rd_rr <= 2'd3;
                        end
                    end
                end
            end

            assign rd_client_data[192 +: 32] = k_client_data0;
            assign rd_client_data[224 +: 32] = k_client_data1;
            assign rd_client_data[256 +: 32] = k_client_data2;
        end
    endgenerate

    // Bank 3 is physically represented as two logical 256x32 lanes. Legacy
    // word offsets preserve their 0..511 numbering; the V-row path reads both
    // lanes at the same token index and returns {high,low} atomically.
    generate
        begin : g_bank3_vrow
            (* ram_style = "block" *) reg [31:0] v_mem_low  [0:255];
            (* ram_style = "block" *) reg [31:0] v_mem_high [0:255];
            reg [31:0] v_client_hold [0:2];
            reg [31:0] v_mem_low_rd_q, v_mem_high_rd_q;
            reg [63:0] vrow_hold_q;
            reg [1:0] v_read_owner_q;
            reg v_read_high_q;
            reg wr_rr;
            reg [1:0] rd_rr;
            reg vrow_lock_active;
            reg [1:0] wr_candidate;
            reg [3:0] rd_candidate;
            reg [8:0] wr_candidate_addr, rd_candidate_addr;
            reg wr_valid, rd_valid, bank_collision;
            reg [1:0] rd_selected_id;
            reg vrow_valid_q;
            wire vrow_lock_grant_i;

            // One physical read address per 256x32 lane, shared by the
            // legacy word interface and the atomic V-row interface.
            wire [7:0] v_mem_rd_addr = vrow_lock_active ?
                                      vrow_index : rd_candidate_addr[8:1];
            wire vrow_read_en = vrow_lock_active && vrow_req &&
                                vrow_ready && !vrow_lock_release;
            wire vlegacy_read_en = !vrow_lock_active && (|rd_grant[11:9]);
            wire v_mem_rd_en = vrow_read_en || vlegacy_read_en;
            wire v_mem_low_rd_en = vrow_read_en || (vlegacy_read_en && !rd_candidate_addr[0]);
            wire v_mem_high_rd_en = vrow_read_en || (vlegacy_read_en && rd_candidate_addr[0]);
            wire [31:0] v_mem_legacy_rd_q = v_read_high_q ?
                                            v_mem_high_rd_q : v_mem_low_rd_q;
            wire [31:0] v_client_data0 = (v_read_owner_q == 2'd0) ? v_mem_legacy_rd_q : v_client_hold[0];
            wire [31:0] v_client_data1 = (v_read_owner_q == 2'd1) ? v_mem_legacy_rd_q : v_client_hold[1];
            wire [31:0] v_client_data2 = (v_read_owner_q == 2'd2) ? v_mem_legacy_rd_q : v_client_hold[2];
            wire [63:0] vrow_data_out = (v_read_owner_q == 2'd3) ?
                                        {v_mem_high_rd_q,v_mem_low_rd_q} : vrow_hold_q;

            always @* begin
                wr_candidate = 2'b00;
                rd_candidate = 4'b0000;
                wr_candidate_addr = 9'd0;
                rd_candidate_addr = 9'd0;
                wr_valid = 1'b0;
                rd_valid = 1'b0;
                bank_collision = 1'b0;
                rd_selected_id = 2'd0;

                // A pending or active V-row reservation blocks new Bank-3
                // writes, preserving a stable committed-row snapshot.
                if (!vrow_lock_req && !vrow_lock_active) begin
                    if (!wr_rr) begin
                        if (wr_req[6]) begin
                            wr_candidate[0] = 1'b1;
                            wr_candidate_addr = wr_addr[54 +: 9];
                        end else if (wr_req[7]) begin
                            wr_candidate[1] = 1'b1;
                            wr_candidate_addr = wr_addr[63 +: 9];
                        end
                    end else begin
                        if (wr_req[7]) begin
                            wr_candidate[1] = 1'b1;
                            wr_candidate_addr = wr_addr[63 +: 9];
                        end else if (wr_req[6]) begin
                            wr_candidate[0] = 1'b1;
                            wr_candidate_addr = wr_addr[54 +: 9];
                        end
                    end
                end
                wr_valid = |wr_candidate;

                // Four-way round robin: legacy read clients 0..2 and the
                // V-row reservation requester (client 3).
                if (!vrow_lock_active) begin
                    case (rd_rr)
                        2'd0: begin
                            if (rd_req[9]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[81 +: 9]; end
                            else if (rd_req[10]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[90 +: 9]; end
                            else if (rd_req[11]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[99 +: 9]; end
                            else if (vrow_lock_req) rd_candidate[3]=1'b1;
                        end
                        2'd1: begin
                            if (rd_req[10]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[90 +: 9]; end
                            else if (rd_req[11]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[99 +: 9]; end
                            else if (vrow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[9]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[81 +: 9]; end
                        end
                        2'd2: begin
                            if (rd_req[11]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[99 +: 9]; end
                            else if (vrow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[9]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[81 +: 9]; end
                            else if (rd_req[10]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[90 +: 9]; end
                        end
                        default: begin
                            if (vrow_lock_req) rd_candidate[3]=1'b1;
                            else if (rd_req[9]) begin rd_candidate[0]=1'b1; rd_candidate_addr=rd_addr[81 +: 9]; end
                            else if (rd_req[10]) begin rd_candidate[1]=1'b1; rd_candidate_addr=rd_addr[90 +: 9]; end
                            else if (rd_req[11]) begin rd_candidate[2]=1'b1; rd_candidate_addr=rd_addr[99 +: 9]; end
                        end
                    endcase
                end
                rd_valid = |rd_candidate;
                if (rd_candidate[0]) rd_selected_id = 2'd0;
                else if (rd_candidate[1]) rd_selected_id = 2'd1;
                else if (rd_candidate[2]) rd_selected_id = 2'd2;
                else rd_selected_id = 2'd3;

                bank_collision = wr_valid && rd_valid &&
                                 !rd_candidate[3] &&
                                 (wr_candidate_addr == rd_candidate_addr);

                wr_grant[6 +: 2] = bank_collision ? 2'b00 : wr_candidate;
                rd_grant[9 +: 3] = (bank_collision || rd_candidate[3]) ?
                                   3'b000 : rd_candidate[2:0];
            end

            assign vrow_lock_grant_i = !rst && !vrow_lock_active &&
                                       vrow_lock_req && rd_candidate[3];
            assign vrow_lock_grant = vrow_lock_grant_i;
            assign vrow_ready = vrow_lock_active && !rst;
            assign vrow_valid = vrow_valid_q;
            assign vrow_data = vrow_data_out;

            assign collision_fault[3] = bank_collision;
            assign fault_client_id[11:9] = bank_collision ?
                {wr_candidate[1], rd_selected_id} : 3'd0;
            assign fault_address_bus[54 +: 9] =
                bank_collision ? rd_candidate_addr : 9'd0;
            assign fault_address_bus[63 +: 9] =
                bank_collision ? wr_candidate_addr : 9'd0;

            always @(posedge clk) begin
                if (rst) begin
                    wr_rr <= 1'b0;
                    rd_rr <= 2'd0;
                    vrow_lock_active <= 1'b0;
                    vrow_valid_q <= 1'b0;
                    v_read_owner_q <= 2'd0;
                    v_read_high_q <= 1'b0;
                end else begin
                    vrow_valid_q <= 1'b0;
                    if (v_mem_rd_en) begin
                        if (v_mem_low_rd_en) v_mem_low_rd_q <= v_mem_low[v_mem_rd_addr];
                        if (v_mem_high_rd_en) v_mem_high_rd_q <= v_mem_high[v_mem_rd_addr];
                        case (v_read_owner_q)
                            2'd0: v_client_hold[0] <= v_mem_legacy_rd_q;
                            2'd1: v_client_hold[1] <= v_mem_legacy_rd_q;
                            2'd2: v_client_hold[2] <= v_mem_legacy_rd_q;
                            default: vrow_hold_q <= {v_mem_high_rd_q,v_mem_low_rd_q};
                        endcase
                        if (vrow_read_en) v_read_owner_q <= 2'd3;
                        else if (rd_grant[9]) begin v_read_owner_q <= 2'd0; v_read_high_q <= rd_candidate_addr[0]; end
                        else if (rd_grant[10]) begin v_read_owner_q <= 2'd1; v_read_high_q <= rd_candidate_addr[0]; end
                        else if (rd_grant[11]) begin v_read_owner_q <= 2'd2; v_read_high_q <= rd_candidate_addr[0]; end
                    end
                    if (vrow_lock_release && vrow_lock_active) begin
                        vrow_lock_active <= 1'b0;
                    end else if (vrow_lock_grant_i) begin
                        vrow_lock_active <= 1'b1;
                        rd_rr <= 2'd0;
                    end else if (vrow_lock_active) begin
                        if (vrow_req && vrow_ready) begin
                            vrow_valid_q <= 1'b1;
                        end
                    end else begin
                        if (wr_grant[6]) begin
                            if (wr_addr[54])
                                v_mem_high[wr_addr[62:55]] <= wr_data[192 +: 32];
                            else
                                v_mem_low[wr_addr[62:55]] <= wr_data[192 +: 32];
                            wr_rr <= 1'b1;
                        end else if (wr_grant[7]) begin
                            if (wr_addr[63])
                                v_mem_high[wr_addr[71:64]] <= wr_data[224 +: 32];
                            else
                                v_mem_low[wr_addr[71:64]] <= wr_data[224 +: 32];
                            wr_rr <= 1'b0;
                        end

                        if (rd_grant[9]) begin
                            rd_rr <= 2'd1;
                        end else if (rd_grant[10]) begin
                            rd_rr <= 2'd2;
                        end else if (rd_grant[11]) begin
                            rd_rr <= 2'd3;
                        end
                    end
                end
            end

            assign rd_client_data[288 +: 32] = v_client_data0;
            assign rd_client_data[320 +: 32] = v_client_data1;
            assign rd_client_data[352 +: 32] = v_client_data2;
        end
    endgenerate

endmodule


// M11.1 KV controller: one in-flight append and one in-flight prefix-read request.
// Token-valid metadata is maintained internally; SRAM contents are never reset.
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
    input  wire         vrow_lock_pending,
    input  wire         krow_lock_pending,
    input  wire [7:0]   krow_base_index,
    input  wire [8:0]   krow_count,
    output reg          krow_range_valid,
    input  wire [7:0]   vrow_base_index,
    input  wire [8:0]   vrow_count,
    output reg          vrow_range_valid,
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
    assign append_ready = (append_state == APP_IDLE) && !abort_append &&
                          !vrow_lock_pending && !krow_lock_pending &&
                          !(invalidate_token && (invalidate_token_index == append_token_index));
    assign prefix_req_ready = !prefix_active && token_valid[prefix_token_index] && !(invalidate_token && (invalidate_token_index == prefix_token_index)) && !(append_valid && append_ready && (append_token_index == prefix_token_index));

    integer vrow_scan;
    integer krow_scan;
    wire [8:0] krow_end = {1'b0, krow_base_index} + krow_count;
    wire [8:0] vrow_end = {1'b0, vrow_base_index} + vrow_count;
    always @* begin
        krow_range_valid = 1'b1;
        if (krow_end > 9'd256 || krow_count == 0) begin
            krow_range_valid = 1'b0;
        end else begin
            for (krow_scan = 0; krow_scan < 256; krow_scan = krow_scan + 1) begin
                if ((krow_scan >= {1'b0, krow_base_index}) && (krow_scan < krow_end)) begin
                    if (!token_valid[krow_scan])
                        krow_range_valid = 1'b0;
                end
            end
        end

        vrow_range_valid = 1'b1;
        if (vrow_end > 9'd256 || vrow_count == 0) begin
            vrow_range_valid = 1'b0;
        end else begin
            for (vrow_scan = 0; vrow_scan < 256; vrow_scan = vrow_scan + 1) begin
                if ((vrow_scan >= {1'b0, vrow_base_index}) && (vrow_scan < vrow_end)) begin
                    if (!token_valid[vrow_scan])
                        vrow_range_valid = 1'b0;
                end
            end
        end
    end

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
            rd_addr[63 +: 9] = {prefix_index_q,1'b0} + prefix_half_q;
        end
        if (prefix_active && token_valid[prefix_index_q] && !prefix_token_invalidating && !v_issued) begin
            rd_req[10] = 1'b1;
            rd_addr[90 +: 9] = {prefix_index_q,1'b0} + prefix_half_q;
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
