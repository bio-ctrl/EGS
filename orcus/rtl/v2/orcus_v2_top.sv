// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 integrated top.
// Host-facing control is limited to atomic 320-bit descriptor submission,
// completion/fault/status observation, and the external DMA boundary used only
// by WEIGHT_LOAD / INPUT_TOKEN_LOAD ingress and final OUTPUT_WRITEBACK writes.
// No host KV-cache or intermediate activation SRAM ports are exposed.
// tile_ingress_* and ring_result_* are local tile-fabric datapath interfaces,
// not host/management interfaces.
module orcus_v2_top (
    input  wire         clk,
    input  wire         rst,

    input  wire         host_valid,
    output wire         host_ready,
    input  wire [319:0] host_descriptor,
    output wire         host_error,

    // Initialization-only SRAM write aperture. INPUT_TOKEN_LOAD is the only
    // descriptor-driven in-run input path into Bank 1; intermediate/KV egress is forbidden.
    input  wire         init_enable,
    input  wire         init_valid,
    output wire         init_ready,
    input  wire [10:0]  init_global_word_addr,
    input  wire [31:0]  init_data,

    output wire         dma_ar_valid,
    input  wire         dma_ar_ready,
    output wire [61:0]  dma_ar_addr,
    output wire [4:0]   dma_ar_burst_words,
    input  wire         dma_r_valid,
    output wire         dma_r_ready,
    input  wire [31:0]  dma_r_data,
    input  wire         dma_r_last,
    input  wire         dma_r_error,
    output wire         dma_aw_valid,
    input  wire         dma_aw_ready,
    output wire [61:0]  dma_aw_addr,
    output wire [4:0]   dma_aw_burst_words,
    output wire         dma_w_valid,
    input  wire         dma_w_ready,
    output wire [31:0]  dma_w_data,
    output wire         dma_w_last,
    input  wire         dma_b_valid,
    output wire         dma_b_ready,
    input  wire         dma_b_error,

    output wire         completion_valid,
    input  wire         completion_ready,
    output wire [63:0]  completion_record,

    output wire         fault_valid,
    output wire [3:0]   fault_code,
    output wire [7:0]   fault_opcode,
    output wire [10:0]  fault_global_word_addr,
    output wire [1:0]   fault_bank,
    output wire [2:0]   fault_client,
    output wire [3:0]   state_debug,

    // Local tile-fabric receive boundary. This is not a host activation port.
    output wire         tile_ingress_valid,
    input  wire         tile_ingress_ready,
    output wire [31:0]  tile_ingress_payload,
    output wire [1:0]   tile_ingress_destination,
    output wire         tile_ingress_last,
    output wire         ring_result_valid,
    input  wire         ring_result_ready,
    output wire [79:0]  ring_result,

    // Rev 1.5.3: saturating, handshake-derived host-boundary byte ledger.
    output reg  [63:0]  host_dma_read_address_handshakes,
    output reg  [63:0]  host_dma_read_bytes,
    output reg  [63:0]  host_dma_write_address_handshakes,
    output reg  [63:0]  host_dma_write_bytes,
    output reg  [63:0]  host_initialization_preload_bytes,
    output reg  [63:0]  host_allowed_input_ingress_bytes,
    output reg  [63:0]  host_final_output_egress_bytes,
    output reg  [63:0]  host_forbidden_intermediate_bytes,
    output reg  [63:0]  host_forbidden_kv_bytes,
    output reg         host_traffic_counter_overflow
);
    wire [319:0] engine_descriptor;
    wire sequencer_host_ready;
    reg inference_started;
    wire init_window = init_enable && !inference_started &&
                       (state_debug == 4'd1) && !host_valid;
    wire [1:0] init_bank = init_global_word_addr[10:9];
    wire [2:0] init_write_client = {init_bank,1'b1};
    wire [7:0] init_wr_req;
    wire [71:0] init_wr_addr;
    wire [255:0] init_wr_data;
    assign init_wr_req = (init_valid && init_window) ? (8'b1 << (init_bank*2 + 1)) : 8'd0;
    assign init_wr_addr = (init_valid && init_window) ?
        (72'd0 | ({{63{1'b0}},init_global_word_addr[8:0]} << ((init_bank*2 + 1)*9))) : 72'd0;
    assign init_wr_data = (init_valid && init_window) ?
        (256'd0 | ({{224{1'b0}},init_data} << ((init_bank*2 + 1)*32))) : 256'd0;
    wire [7:0] wr_grant;
    wire kv_engine_append_ready, kv_engine_prefix_ready;
    wire kv_engine_append_done, kv_engine_prefix_done;
    wire vrow_lock_pending;
    wire krow_lock_pending;
    wire krow_range_valid;
    wire vrow_range_valid;
    wire vrow_lock_grant, vrow_lock_release, vrow_req, vrow_ready, vrow_valid;
    wire [7:0] vrow_index;
    wire [63:0] vrow_data;
    assign init_ready = init_window && init_valid && wr_grant[init_bank*2 + 1];
    assign host_ready = sequencer_host_ready && !init_enable;

    always @(posedge clk) begin
        if (rst) inference_started <= 1'b0;
        else if (host_valid && host_ready) inference_started <= 1'b1;
    end

    // Count only accepted ready/valid transfers. WEIGHT_LOAD reads are model-weight
    // ingress; INPUT_TOKEN_LOAD reads are token/parameter ingress. OUTPUT_WRITEBACK
    // writes are final egress. Any other DMA payload during
    // descriptor execution is classified as forbidden intermediate traffic.
    // The host KV counter is structurally zero: no host KV port exists.
    always @(posedge clk) begin
        if (rst) begin
            host_dma_read_address_handshakes <= 64'd0;
            host_dma_read_bytes <= 64'd0;
            host_dma_write_address_handshakes <= 64'd0;
            host_dma_write_bytes <= 64'd0;
            host_initialization_preload_bytes <= 64'd0;
            host_allowed_input_ingress_bytes <= 64'd0;
            host_final_output_egress_bytes <= 64'd0;
            host_forbidden_intermediate_bytes <= 64'd0;
            host_forbidden_kv_bytes <= 64'd0;
            host_traffic_counter_overflow <= 1'b0;
        end else begin
            if (dma_ar_valid && dma_ar_ready) begin
                if (&host_dma_read_address_handshakes)
                    host_traffic_counter_overflow <= 1'b1;
                else
                    host_dma_read_address_handshakes <= host_dma_read_address_handshakes + 1'b1;
            end
            if (dma_r_valid && dma_r_ready) begin
                if (host_dma_read_bytes > 64'hffff_ffff_ffff_fffb)
                    host_traffic_counter_overflow <= 1'b1;
                else
                    host_dma_read_bytes <= host_dma_read_bytes + 64'd4;
                if (engine_descriptor[7:0] == 8'h01) begin
                    if (host_initialization_preload_bytes > 64'hffff_ffff_ffff_fffb)
                        host_traffic_counter_overflow <= 1'b1;
                    else
                        host_initialization_preload_bytes <= host_initialization_preload_bytes + 64'd4;
                end else if (engine_descriptor[7:0] == 8'h0C) begin
                    if (host_allowed_input_ingress_bytes > 64'hffff_ffff_ffff_fffb)
                        host_traffic_counter_overflow <= 1'b1;
                    else
                        host_allowed_input_ingress_bytes <= host_allowed_input_ingress_bytes + 64'd4;
                end else begin
                    if (host_forbidden_intermediate_bytes > 64'hffff_ffff_ffff_fffb)
                        host_traffic_counter_overflow <= 1'b1;
                    else
                        host_forbidden_intermediate_bytes <= host_forbidden_intermediate_bytes + 64'd4;
                end
            end
            if (dma_aw_valid && dma_aw_ready) begin
                if (&host_dma_write_address_handshakes)
                    host_traffic_counter_overflow <= 1'b1;
                else
                    host_dma_write_address_handshakes <= host_dma_write_address_handshakes + 1'b1;
            end
            if (dma_w_valid && dma_w_ready) begin
                if (host_dma_write_bytes > 64'hffff_ffff_ffff_fffb)
                    host_traffic_counter_overflow <= 1'b1;
                else
                    host_dma_write_bytes <= host_dma_write_bytes + 64'd4;
                if (engine_descriptor[7:0] == 8'h08) begin
                    if (host_final_output_egress_bytes > 64'hffff_ffff_ffff_fffb)
                        host_traffic_counter_overflow <= 1'b1;
                    else
                        host_final_output_egress_bytes <= host_final_output_egress_bytes + 64'd4;
                end else begin
                    if (host_forbidden_intermediate_bytes > 64'hffff_ffff_ffff_fffb)
                        host_traffic_counter_overflow <= 1'b1;
                    else
                        host_forbidden_intermediate_bytes <= host_forbidden_intermediate_bytes + 64'd4;
                end
            end
        end
    end

    wire weight_load_req, weight_load_ready, weight_load_done, weight_load_error;
    wire input_token_load_req, input_token_load_ready, input_token_load_done, input_token_load_error;
    wire compute_req, compute_ready, compute_done, compute_error;
    wire ring_transfer_req, ring_transfer_ready, ring_transfer_done, ring_transfer_error;
    wire softmax_req, softmax_ready, softmax_done, softmax_error;
    wire rmsnorm_req, rmsnorm_ready, rmsnorm_done, rmsnorm_error;
    wire kv_append_req, kv_append_ready, kv_append_done, kv_append_error;
    wire kv_prefix_req, kv_prefix_ready, kv_prefix_done, kv_prefix_error;
    wire output_writeback_req, output_writeback_ready, output_writeback_done, output_writeback_error;
    wire postprocess_req, postprocess_ready, postprocess_done, postprocess_error;
    reg [15:0] engine_completed_units;

    wire [7:0] dma_wr_req, compute_wr_req, vector_wr_req, kv_wr_req, postprocess_wr_req;
    wire [71:0] dma_wr_addr, compute_wr_addr, vector_wr_addr, kv_wr_addr, postprocess_wr_addr;
    wire [255:0] dma_wr_data, compute_wr_data, vector_wr_data, kv_wr_data, postprocess_wr_data;
    wire [11:0] dma_rd_req, compute_rd_req, ring_rd_req, vector_rd_req, kv_rd_req, postprocess_rd_req;
    wire [107:0] dma_rd_addr, compute_rd_addr, ring_rd_addr, vector_rd_addr, kv_rd_addr, postprocess_rd_addr;
    wire [383:0] rd_client_data;
    wire [11:0] rd_grant;
    wire [3:0] collision_fault;
    wire [11:0] fault_client_id;
    wire [71:0] fault_address_bus;

    wire [3:0] ring_local_valid, ring_local_ready;
    wire [143:0] ring_local_flit;
    wire [3:0] ring_tile_valid, ring_tile_ready;
    wire [143:0] ring_tile_flit;
    wire [3:0] ring_link_valid, ring_link_ready;
    wire [143:0] ring_link_flit;
    wire ring_rx_valid;
    wire [31:0] ring_rx_payload;
    wire [1:0] ring_rx_destination;
    wire ring_rx_last;
    wire ring_rx_result_valid;
    wire [79:0] ring_rx_result;

    wire [15:0] dma_completed_units, compute_completed_units;
    wire [15:0] legacy_compute_completed_units, qk_completed_units;
    wire [15:0] ring_completed_units, vector_completed_units, kv_completed_units;

    // The descriptor queue is instantiated inside the sequencer. It accepts
    // the complete 320-bit command atomically and has no host SRAM/KV aperture.
    orcus_v2_sequencer sequencer (
        .clk(clk), .rst(rst),
        .host_valid(host_valid && !init_enable), .host_ready(sequencer_host_ready),
        .host_descriptor(host_descriptor), .host_error(host_error),
        .engine_descriptor(engine_descriptor),
        .weight_load_req(weight_load_req), .weight_load_ready(weight_load_ready),
        .weight_load_done(weight_load_done), .weight_load_error(weight_load_error),
        .input_token_load_req(input_token_load_req),
        .input_token_load_ready(input_token_load_ready),
        .input_token_load_done(input_token_load_done),
        .input_token_load_error(input_token_load_error),
        .compute_req(compute_req), .compute_ready(compute_ready),
        .compute_done(compute_done), .compute_error(compute_error),
        .ring_transfer_req(ring_transfer_req), .ring_transfer_ready(ring_transfer_ready),
        .ring_transfer_done(ring_transfer_done), .ring_transfer_error(ring_transfer_error),
        .softmax_req(softmax_req), .softmax_ready(softmax_ready),
        .softmax_done(softmax_done), .softmax_error(softmax_error),
        .rmsnorm_req(rmsnorm_req), .rmsnorm_ready(rmsnorm_ready),
        .rmsnorm_done(rmsnorm_done), .rmsnorm_error(rmsnorm_error),
        .kv_append_req(kv_append_req), .kv_append_ready(kv_append_ready),
        .kv_append_done(kv_append_done), .kv_append_error(kv_append_error),
        .kv_prefix_req(kv_prefix_req), .kv_prefix_ready(kv_prefix_ready),
        .kv_prefix_done(kv_prefix_done), .kv_prefix_error(kv_prefix_error),
        .output_writeback_req(output_writeback_req),
        .output_writeback_ready(output_writeback_ready),
        .output_writeback_done(output_writeback_done),
        .output_writeback_error(output_writeback_error),
        .postprocess_req(postprocess_req), .postprocess_ready(postprocess_ready),
        .postprocess_done(postprocess_done), .postprocess_error(postprocess_error),
        .engine_completed_units(engine_completed_units),
        .collision_fault(collision_fault), .fault_client_id(fault_client_id),
        .fault_address_bus(fault_address_bus),
        .completion_valid(completion_valid), .completion_ready(completion_ready),
        .completion_record(completion_record),
        .fault_valid(fault_valid), .fault_code(fault_code),
        .fault_opcode(fault_opcode), .fault_global_word_addr(fault_global_word_addr),
        .fault_bank(fault_bank), .fault_client(fault_client),
        .state_debug(state_debug)
    );

    // WEIGHT_LOAD and OUTPUT_WRITEBACK share one descriptor-driven DMA master.
    wire dma_cmd_valid = weight_load_req || input_token_load_req || output_writeback_req;
    wire dma_cmd_ready, dma_done, dma_error;
    assign weight_load_ready = dma_cmd_ready;
    assign input_token_load_ready = dma_cmd_ready;
    assign output_writeback_ready = dma_cmd_ready;
    assign weight_load_done = dma_done;
    assign input_token_load_done = dma_done;
    assign output_writeback_done = dma_done;
    assign weight_load_error = dma_error;
    assign input_token_load_error = dma_error;
    assign output_writeback_error = dma_error;

    orcus_v2_dma_engine dma_engine (
        .clk(clk), .rst(rst), .cmd_valid(dma_cmd_valid), .cmd_ready(dma_cmd_ready),
        .descriptor(engine_descriptor), .done(dma_done), .error(dma_error),
        .completed_units(dma_completed_units),
        .ar_valid(dma_ar_valid), .ar_ready(dma_ar_ready), .ar_addr(dma_ar_addr),
        .ar_burst_words(dma_ar_burst_words), .r_valid(dma_r_valid), .r_ready(dma_r_ready),
        .r_data(dma_r_data), .r_last(dma_r_last), .r_error(dma_r_error),
        .aw_valid(dma_aw_valid), .aw_ready(dma_aw_ready), .aw_addr(dma_aw_addr),
        .aw_burst_words(dma_aw_burst_words), .w_valid(dma_w_valid), .w_ready(dma_w_ready),
        .w_data(dma_w_data), .w_last(dma_w_last), .b_valid(dma_b_valid),
        .b_ready(dma_b_ready), .b_error(dma_b_error),
        .wr_req(dma_wr_req), .wr_addr(dma_wr_addr), .wr_data(dma_wr_data),
        .wr_grant(wr_grant), .rd_req(dma_rd_req), .rd_addr(dma_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data)
    );

    wire qk_stream_mode = (engine_descriptor[7:0] == 8'h0E);
    wire qk_mode = ((engine_descriptor[7:0] == 8'h02) && engine_descriptor[44]) || qk_stream_mode;
    wire compute_done_i, compute_error_i, compute_cmd_ready;
    wire qk_done_i, qk_error_i, qk_cmd_ready;
    wire [11:0] qk_rd_req;
    wire [107:0] qk_rd_addr;
    wire [7:0] qk_wr_req;
    wire [71:0] qk_wr_addr;
    wire [255:0] qk_wr_data;
    wire qk_krow_lock_req, qk_krow_lock_grant, qk_krow_lock_release;
    wire qk_krow_req, qk_krow_ready, qk_krow_valid;
    wire [7:0] qk_krow_index;
    wire [63:0] qk_krow_data;
    wire qk_score_stream_valid, qk_score_stream_ready, qk_score_stream_last;
    wire [31:0] qk_score_stream_data;
    wire vector_cmd_ready, vector_done_i, vector_error_i;
    wire vector_cmd_valid = softmax_req || rmsnorm_req || (qk_stream_mode && compute_req);

    wire [11:0] legacy_compute_rd_req;
    wire [107:0] legacy_compute_rd_addr;
    wire [7:0] legacy_compute_wr_req;
    wire [71:0] legacy_compute_wr_addr;
    wire [255:0] legacy_compute_wr_data;

    assign compute_ready = qk_mode ? (qk_cmd_ready && (!qk_stream_mode || vector_cmd_ready)) : compute_cmd_ready;
    assign compute_done = qk_mode ? qk_done_i : compute_done_i;
    assign compute_error = qk_mode ? (qk_error_i || (qk_stream_mode && vector_error_i)) : compute_error_i;
    assign compute_completed_units = qk_mode ? qk_completed_units :
                                                  legacy_compute_completed_units;
    assign compute_rd_req = qk_mode ? qk_rd_req : legacy_compute_rd_req;
    assign compute_rd_addr = qk_mode ? qk_rd_addr : legacy_compute_rd_addr;
    assign compute_wr_req = qk_mode ? qk_wr_req : legacy_compute_wr_req;
    assign compute_wr_addr = qk_mode ? qk_wr_addr : legacy_compute_wr_addr;
    assign compute_wr_data = qk_mode ? qk_wr_data : legacy_compute_wr_data;
    assign krow_lock_pending = qk_krow_lock_req;

    orcus_v2_compute_engine compute_engine (
        .clk(clk), .rst(rst), .cmd_valid(compute_req && !qk_mode), .cmd_ready(compute_cmd_ready),
        .descriptor(engine_descriptor), .done(compute_done_i), .error(compute_error_i),
        .completed_units(legacy_compute_completed_units),
        .rd_req(legacy_compute_rd_req), .rd_addr(legacy_compute_rd_addr), .rd_grant(rd_grant),
        .rd_client_data(rd_client_data),
        .wr_req(legacy_compute_wr_req), .wr_addr(legacy_compute_wr_addr),
        .wr_data(legacy_compute_wr_data), .wr_grant(wr_grant)
    );

    orcus_v2_qk_score_engine qk_score_engine (
        .clk(clk), .rst(rst), .cmd_valid(compute_req && qk_mode), .cmd_ready(qk_cmd_ready),
        .descriptor(engine_descriptor), .done(qk_done_i), .error(qk_error_i),
        .completed_units(qk_completed_units),
        .rd_req(qk_rd_req), .rd_addr(qk_rd_addr), .rd_grant(rd_grant),
        .rd_client_data(rd_client_data),
        .wr_req(qk_wr_req), .wr_addr(qk_wr_addr), .wr_data(qk_wr_data),
        .wr_grant(wr_grant),
        .krow_lock_req(qk_krow_lock_req), .krow_lock_grant(qk_krow_lock_grant),
        .krow_lock_release(qk_krow_lock_release), .krow_req(qk_krow_req),
        .krow_index(qk_krow_index), .krow_ready(qk_krow_ready),
        .krow_valid(qk_krow_valid), .krow_data(qk_krow_data),
        .krow_range_valid(krow_range_valid),
        .score_stream_valid(qk_score_stream_valid),
        .score_stream_ready(qk_score_stream_ready),
        .score_stream_data(qk_score_stream_data),
        .score_stream_last(qk_score_stream_last),
        .softmax_done(vector_done_i), .softmax_error(vector_error_i)
    );

    wire ring_done_i, ring_error_i, ring_cmd_ready;
    wire ring_stage_ready, ring_stage_error;
    wire [7:0] ring_stage_wr_req;
    wire [71:0] ring_stage_wr_addr;
    wire [255:0] ring_stage_wr_data;
    wire ring_stage_mode = (engine_descriptor[7:0] == 8'h03) &&
                           (engine_descriptor[191:128] != 64'd0);
    assign ring_transfer_ready = ring_cmd_ready;
    assign ring_transfer_done = ring_done_i;
    assign ring_transfer_error = ring_error_i | ring_stage_error;

    orcus_v2_ring_sram_stager ring_sram_stager (
        .clk(clk), .rst(rst),
        .start(ring_transfer_req && ring_cmd_ready && ring_stage_mode),
        .destination_byte_address(engine_descriptor[189:128]),
        .destination_tile(engine_descriptor[43:36]),
        .word_count(engine_descriptor[35:20]),
        .rx_valid(ring_rx_valid), .rx_payload(ring_rx_payload),
        .rx_destination(ring_rx_destination), .rx_last(ring_rx_last),
        .rx_ready(ring_stage_ready), .wr_grant(wr_grant),
        .wr_req(ring_stage_wr_req), .wr_addr(ring_stage_wr_addr),
        .wr_data(ring_stage_wr_data), .error(ring_stage_error)
    );

    orcus_v2_ring_bridge ring_bridge (
        .clk(clk), .rst(rst), .cmd_valid(ring_transfer_req), .cmd_ready(ring_cmd_ready),
        .descriptor(engine_descriptor), .done(ring_done_i), .error(ring_error_i),
        .completed_units(ring_completed_units),
        .rd_req(ring_rd_req), .rd_addr(ring_rd_addr), .rd_grant(rd_grant),
        .rd_client_data(rd_client_data),
        .local_valid(ring_local_valid), .local_ready(ring_local_ready),
        .local_flit(ring_local_flit), .tile_valid(ring_tile_valid),
        .tile_ready(ring_tile_ready), .tile_flit(ring_tile_flit),
        .rx_valid(ring_rx_valid), .rx_ready(ring_stage_mode ? ring_stage_ready : tile_ingress_ready),
        .rx_payload(ring_rx_payload), .rx_destination(ring_rx_destination),
        .rx_last(ring_rx_last),
        .rx_result_valid(ring_rx_result_valid), .rx_result_ready(ring_result_ready),
        .rx_result(ring_rx_result)
    );
    assign tile_ingress_valid = ring_rx_valid;
    assign tile_ingress_payload = ring_rx_payload;
    assign tile_ingress_destination = ring_rx_destination;
    assign tile_ingress_last = ring_rx_last;
    assign ring_result_valid = ring_rx_result_valid;
    assign ring_result = ring_rx_result;

        assign softmax_ready = vector_cmd_ready;
    assign rmsnorm_ready = vector_cmd_ready;
    assign softmax_done = vector_done_i;
    assign rmsnorm_done = vector_done_i;
    assign softmax_error = vector_error_i;
    assign rmsnorm_error = vector_error_i;

    orcus_v2_vector_wrapper vector_wrapper (
        .clk(clk), .rst(rst), .cmd_valid(vector_cmd_valid), .cmd_ready(vector_cmd_ready),
        .descriptor(engine_descriptor), .done(vector_done_i), .error(vector_error_i),
        .completed_units(vector_completed_units),
        .wr_req(vector_wr_req), .wr_addr(vector_wr_addr), .wr_data(vector_wr_data),
        .wr_grant(wr_grant), .rd_req(vector_rd_req), .rd_addr(vector_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data),
        .score_stream_valid(qk_score_stream_valid),
        .score_stream_ready(qk_score_stream_ready),
        .score_stream_data(qk_score_stream_data),
        .score_stream_last(qk_score_stream_last)
    );

    wire kv_error_i;
    assign kv_append_ready = kv_engine_append_ready;
    assign kv_prefix_ready = kv_engine_prefix_ready;
    assign kv_append_done = kv_engine_append_done;
    assign kv_prefix_done = kv_engine_prefix_done;
    assign kv_append_error = kv_error_i;
    assign kv_prefix_error = kv_error_i;

    // The active descriptor defines the token range queried against the
    // KV controller's committed-token metadata before a K-row or V-row lock.
    wire [61:0] active_slot1_address = engine_descriptor[189:128];
    // Shared Bank-2 committed-prefix reservation for standalone and fused QK_SCORE.
    wire [7:0] krow_base_index = ((engine_descriptor[7:0] == 8'h02 && engine_descriptor[44]) || (engine_descriptor[7:0] == 8'h0E)) ?
                                 ((active_slot1_address - 62'd4096) >> 3) : 8'd0;
    wire [8:0] krow_count = ((engine_descriptor[7:0] == 8'h02 && engine_descriptor[44]) || (engine_descriptor[7:0] == 8'h0E)) ?
                            engine_descriptor[28:20] : 9'd0;
    wire [7:0] vrow_base_index = (engine_descriptor[7:0] == 8'h0B) ?
                                 ((active_slot1_address - 62'd6144) >> 3) : 8'd0;
    wire [8:0] vrow_count = (engine_descriptor[7:0] == 8'h0B) ?
                            engine_descriptor[28:20] : 9'd0;

    wire [15:0] postprocess_completed_units;

    orcus_v2_postprocess_engine postprocess_engine (
        .clk(clk), .rst(rst), .cmd_valid(postprocess_req), .cmd_ready(postprocess_ready),
        .descriptor(engine_descriptor), .done(postprocess_done), .error(postprocess_error),
        .completed_units(postprocess_completed_units),
        .rd_req(postprocess_rd_req), .rd_addr(postprocess_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data),
        .wr_req(postprocess_wr_req), .wr_addr(postprocess_wr_addr),
        .wr_data(postprocess_wr_data), .wr_grant(wr_grant),
        .vrow_lock_req(vrow_lock_pending), .vrow_lock_grant(vrow_lock_grant),
        .vrow_lock_release(vrow_lock_release), .vrow_req(vrow_req),
        .vrow_index(vrow_index), .vrow_ready(vrow_ready),
        .vrow_valid(vrow_valid), .vrow_data(vrow_data),
        .vrow_range_valid(vrow_range_valid)
    );

    orcus_v2_kv_engine kv_engine (
        .clk(clk), .rst(rst),
        .append_valid(kv_append_req), .append_ready(kv_engine_append_ready),
        .prefix_valid(kv_prefix_req), .prefix_ready(kv_engine_prefix_ready),
        .descriptor(engine_descriptor), .collision_fault(collision_fault),
        .append_done(kv_engine_append_done), .prefix_done(kv_engine_prefix_done),
        .error(kv_error_i), .completed_units(kv_completed_units),
        .wr_req(kv_wr_req), .wr_addr(kv_wr_addr), .wr_data(kv_wr_data),
        .wr_grant(wr_grant), .rd_req(kv_rd_req), .rd_addr(kv_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data),
        .vrow_lock_pending(vrow_lock_pending),
        .krow_lock_pending(krow_lock_pending),
        .krow_base_index(krow_base_index), .krow_count(krow_count),
        .krow_range_valid(krow_range_valid),
        .vrow_base_index(vrow_base_index), .vrow_count(vrow_count),
        .vrow_range_valid(vrow_range_valid)
    );

    // Four independent banks, one read and one write port per bank. All
    // engine requesters use their contract-assigned client IDs. Sequencer
    // dispatch is single-command, and each adapter holds its request stable
    // until the corresponding grant. No host KV/activation client is present.
    wire [7:0] sram_wr_req = dma_wr_req | compute_wr_req | vector_wr_req | kv_wr_req | postprocess_wr_req | init_wr_req | ring_stage_wr_req;
    wire [71:0] sram_wr_addr = dma_wr_addr | compute_wr_addr | vector_wr_addr | kv_wr_addr | postprocess_wr_addr | init_wr_addr | ring_stage_wr_addr;
    wire [255:0] sram_wr_data = dma_wr_data | compute_wr_data | vector_wr_data | kv_wr_data | postprocess_wr_data | init_wr_data | ring_stage_wr_data;
    wire [11:0] sram_rd_req = dma_rd_req | compute_rd_req | ring_rd_req | vector_rd_req | kv_rd_req | postprocess_rd_req;
    wire [107:0] sram_rd_addr = dma_rd_addr | compute_rd_addr | ring_rd_addr | vector_rd_addr | kv_rd_addr | postprocess_rd_addr;

    orcus_v2_activation_ring activation_ring (
        .clk(clk), .rst(rst), .local_valid(ring_local_valid),
        .local_ready(ring_local_ready), .local_flit(ring_local_flit),
        .tile_valid(ring_tile_valid), .tile_ready(ring_tile_ready),
        .tile_flit(ring_tile_flit), .link_valid(ring_link_valid),
        .link_flit(ring_link_flit), .link_ready(ring_link_ready)
    );

    orcus_v2_sram_kv local_sram (
        .clk(clk), .rst(rst),
        .wr_req(sram_wr_req), .wr_addr(sram_wr_addr), .wr_data(sram_wr_data),
        .wr_grant(wr_grant), .rd_req(sram_rd_req), .rd_addr(sram_rd_addr),
        .rd_grant(rd_grant), .rd_client_data(rd_client_data),
        .collision_fault(collision_fault), .fault_client_id(fault_client_id),
        .fault_address_bus(fault_address_bus),
        .krow_lock_req(qk_krow_lock_req), .krow_lock_release(qk_krow_lock_release),
        .krow_req(qk_krow_req), .krow_index(qk_krow_index),
        .krow_lock_grant(qk_krow_lock_grant), .krow_ready(qk_krow_ready),
        .krow_valid(qk_krow_valid), .krow_data(qk_krow_data),
        .vrow_lock_req(vrow_lock_pending), .vrow_lock_grant(vrow_lock_grant),
        .vrow_lock_release(vrow_lock_release), .vrow_req(vrow_req),
        .vrow_index(vrow_index), .vrow_ready(vrow_ready),
        .vrow_valid(vrow_valid), .vrow_data(vrow_data)
    );

    always @* begin
        case (engine_descriptor[7:0])
            8'h01, 8'h08, 8'h0C: engine_completed_units = dma_completed_units;
            8'h02, 8'h0E: engine_completed_units = compute_completed_units;
            8'h03: engine_completed_units = ring_completed_units;
            8'h04, 8'h05: engine_completed_units = vector_completed_units;
            8'h06, 8'h07: engine_completed_units = kv_completed_units;
            8'h09, 8'h0A, 8'h0B, 8'h0D: engine_completed_units = postprocess_completed_units;
            default: engine_completed_units = 16'd0;
        endcase
    end
endmodule
