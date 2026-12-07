// Bounded integrated top-level control proof. Physical SRAM is abstracted by
// orcus_v2_m8_sat_sram_stub.sv; data correctness and real arbitration remain
// the responsibility of the full Icarus closed-loop matrix.
module orcus_v2_m8_stream_sat;
    (* gclk *) reg clk = 1'b0;
    always @($global_clock) clk <= !clk;

    (* anyseq *) reg rst;
    (* anyseq *) reg host_valid;
    (* anyseq *) reg [319:0] host_descriptor;
    (* anyseq *) reg dma_r_valid;
    (* anyseq *) reg [31:0] dma_r_data;
    (* anyseq *) reg dma_r_last;
    (* anyseq *) reg dma_b_valid;

    wire host_ready, host_error;
    wire dma_ar_valid, dma_aw_valid, dma_w_valid;
    wire [61:0] dma_ar_addr, dma_aw_addr;
    wire [4:0] dma_ar_burst_words, dma_aw_burst_words;
    wire dma_r_ready, dma_b_ready;
    wire [31:0] dma_w_data;
    wire dma_w_last;
    wire completion_valid;
    wire [63:0] completion_record;
    wire fault_valid;
    wire [3:0] fault_code;
    wire [7:0] fault_opcode;
    wire [10:0] fault_global_word_addr;
    wire [1:0] fault_bank;
    wire [2:0] fault_client;
    wire [3:0] state_debug;
    wire init_ready;
    wire tile_ingress_valid;
    wire [31:0] tile_ingress_payload;
    wire [1:0] tile_ingress_destination;
    wire tile_ingress_last;
    wire ring_result_valid;
    wire [79:0] ring_result;
    wire [63:0] host_dma_read_address_handshakes, host_dma_read_bytes;
    wire [63:0] host_dma_write_address_handshakes, host_dma_write_bytes;
    wire [63:0] host_initialization_preload_bytes, host_allowed_input_ingress_bytes;
    wire [63:0] host_final_output_egress_bytes, host_forbidden_intermediate_bytes;
    wire [63:0] host_forbidden_kv_bytes;
    wire host_traffic_counter_overflow;
    reg past_valid = 1'b0;

    orcus_v2_top dut (
        .clk(clk), .rst(rst),
        .host_valid(host_valid), .host_ready(host_ready),
        .host_descriptor(host_descriptor), .host_error(host_error),
        .init_enable(1'b0), .init_valid(1'b0), .init_ready(init_ready),
        .init_global_word_addr(11'd0), .init_data(32'd0),
        .dma_ar_valid(dma_ar_valid), .dma_ar_ready(1'b1),
        .dma_ar_addr(dma_ar_addr), .dma_ar_burst_words(dma_ar_burst_words),
        .dma_r_valid(dma_r_valid), .dma_r_ready(dma_r_ready),
        .dma_r_data(dma_r_data), .dma_r_last(dma_r_last), .dma_r_error(1'b0),
        .dma_aw_valid(dma_aw_valid), .dma_aw_ready(1'b1),
        .dma_aw_addr(dma_aw_addr), .dma_aw_burst_words(dma_aw_burst_words),
        .dma_w_valid(dma_w_valid), .dma_w_ready(1'b1),
        .dma_w_data(dma_w_data), .dma_w_last(dma_w_last),
        .dma_b_valid(dma_b_valid), .dma_b_ready(dma_b_ready), .dma_b_error(1'b0),
        .completion_valid(completion_valid), .completion_ready(1'b1),
        .completion_record(completion_record),
        .fault_valid(fault_valid), .fault_code(fault_code), .fault_opcode(fault_opcode),
        .fault_global_word_addr(fault_global_word_addr), .fault_bank(fault_bank),
        .fault_client(fault_client), .state_debug(state_debug),
        .tile_ingress_valid(tile_ingress_valid), .tile_ingress_ready(1'b1),
        .tile_ingress_payload(tile_ingress_payload),
        .tile_ingress_destination(tile_ingress_destination), .tile_ingress_last(tile_ingress_last),
        .ring_result_valid(ring_result_valid), .ring_result_ready(1'b1), .ring_result(ring_result),
        .host_dma_read_address_handshakes(host_dma_read_address_handshakes),
        .host_dma_read_bytes(host_dma_read_bytes),
        .host_dma_write_address_handshakes(host_dma_write_address_handshakes),
        .host_dma_write_bytes(host_dma_write_bytes),
        .host_initialization_preload_bytes(host_initialization_preload_bytes),
        .host_allowed_input_ingress_bytes(host_allowed_input_ingress_bytes),
        .host_final_output_egress_bytes(host_final_output_egress_bytes),
        .host_forbidden_intermediate_bytes(host_forbidden_intermediate_bytes),
        .host_forbidden_kv_bytes(host_forbidden_kv_bytes),
        .host_traffic_counter_overflow(host_traffic_counter_overflow)
    );

    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (!past_valid)
            assume(rst);
        else
            assume(!rst);

        // Only descriptors in the M8 local-execution contract are admitted.
        if (host_valid && host_ready)
            assume(host_descriptor[7:0] == 8'h01 ||
                   host_descriptor[7:0] == 8'h02 ||
                   host_descriptor[7:0] == 8'h03 ||
                   host_descriptor[7:0] == 8'h05 ||
                   host_descriptor[7:0] == 8'h06 ||
                   host_descriptor[7:0] == 8'h08 ||
                   host_descriptor[7:0] == 8'h09 ||
                   host_descriptor[7:0] == 8'h0A ||
                   host_descriptor[7:0] == 8'h0B ||
                   host_descriptor[7:0] == 8'h0C ||
                   host_descriptor[7:0] == 8'h0D ||
                   host_descriptor[7:0] == 8'h0E);

        if (past_valid && $past(host_valid && !host_ready)) begin
            assume(host_valid);
            assume(host_descriptor == $past(host_descriptor));
        end
        if (past_valid && $past(dma_r_valid && !dma_r_ready)) begin
            assume(dma_r_valid);
            assume(dma_r_data == $past(dma_r_data));
            assume(dma_r_last == $past(dma_r_last));
        end
        if (past_valid && $past(dma_b_valid && !dma_b_ready))
            assume(dma_b_valid);

        // Bounded top-level safety invariants.
        assert(dut.qk_score_engine.fifo_count <= 2);
        assert(dut.qk_score_engine.score_write_count_q <= dut.qk_score_engine.key_count_q);
        assert(dut.vector_wrapper.stream_count_q <= dut.vector_wrapper.length_q);
        assert(dut.qk_score_engine.score_stream_last == 1'b0 ||
               dut.qk_score_engine.score_stream_valid == 1'b1);
        assert(host_forbidden_intermediate_bytes == 0);
        assert(host_forbidden_kv_bytes == 0);
        assert(!host_traffic_counter_overflow);

        // Ready/valid payload stability under downstream backpressure.
        if (past_valid &&
            $past(dut.qk_score_engine.score_stream_valid &&
                  !dut.qk_score_engine.score_stream_ready)) begin
            assert(dut.qk_score_engine.score_stream_valid);
            assert(dut.qk_score_engine.score_stream_data ==
                   $past(dut.qk_score_engine.score_stream_data));
            assert(dut.qk_score_engine.score_stream_last ==
                   $past(dut.qk_score_engine.score_stream_last));
        end
    end
endmodule
