// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// M11.6 shell-neutral AWS F2 Custom Logic boundary adapter.
// This is NOT an AWS AFI-ready shell top: bind these explicit ports to the
// selected HDK release's cl_ports.vh and supported DMA/SDE path.
module orcus_v2_aws_f2_cl (
    input  wire         f2_clk,
    input  wire         f2_resetn,
    input  wire         s_desc_valid,
    output wire         s_desc_ready,
    output wire         m_host_error,
    input  wire [319:0] s_desc_data,
    input  wire         s_init_valid,
    output wire         s_init_ready,
    input  wire [10:0]  s_init_word_addr,
    input  wire [31:0]  s_init_data,
    output wire         m_dma_ar_valid,
    input  wire         m_dma_ar_ready,
    output wire [61:0]  m_dma_ar_addr,
    output wire [4:0]   m_dma_ar_words,
    input  wire         m_dma_r_valid,
    output wire         m_dma_r_ready,
    input  wire [31:0]  m_dma_r_data,
    input  wire         m_dma_r_last,
    input  wire         m_dma_r_error,
    output wire         m_dma_aw_valid,
    input  wire         m_dma_aw_ready,
    output wire [61:0]  m_dma_aw_addr,
    output wire [4:0]   m_dma_aw_words,
    output wire         m_dma_w_valid,
    input  wire         m_dma_w_ready,
    output wire [31:0]  m_dma_w_data,
    output wire         m_dma_w_last,
    input  wire         m_dma_b_valid,
    output wire         m_dma_b_ready,
    input  wire         m_dma_b_error,
    output wire         m_completion_valid,
    input  wire         m_completion_ready,
    output wire [63:0]  m_completion_record,
    output wire         m_fault_valid,
    output wire [3:0]   m_fault_code,
    output wire [7:0]   m_fault_opcode,
    output wire [10:0]  m_fault_word_addr,
    output wire [1:0]   m_fault_bank,
    output wire [2:0]   m_fault_client,
    output wire [3:0]   debug_state,
    output wire [63:0]  forbidden_intermediate_bytes,
    output wire [63:0]  forbidden_kv_bytes,
    output wire         traffic_counter_overflow
);
    wire host_error;
    assign m_host_error = host_error;
    wire tile_ingress_valid, ring_result_valid;
    wire [31:0] tile_ingress_payload;
    wire [1:0] tile_ingress_destination;
    wire tile_ingress_last;
    wire [79:0] ring_result;
    wire [63:0] read_addr_count, read_byte_count, write_addr_count, write_byte_count;
    wire [63:0] preload_bytes, input_bytes, output_bytes;

    orcus_v2_top u_orcus (
        .clk(f2_clk),.rst(!f2_resetn),
        .host_valid(s_desc_valid),.host_ready(s_desc_ready),
        .host_descriptor(s_desc_data),.host_error(host_error),
        .init_enable(s_init_valid),.init_valid(s_init_valid),.init_ready(s_init_ready),
        .init_global_word_addr(s_init_word_addr),.init_data(s_init_data),
        .dma_ar_valid(m_dma_ar_valid),.dma_ar_ready(m_dma_ar_ready),
        .dma_ar_addr(m_dma_ar_addr),.dma_ar_burst_words(m_dma_ar_words),
        .dma_r_valid(m_dma_r_valid),.dma_r_ready(m_dma_r_ready),
        .dma_r_data(m_dma_r_data),.dma_r_last(m_dma_r_last),.dma_r_error(m_dma_r_error),
        .dma_aw_valid(m_dma_aw_valid),.dma_aw_ready(m_dma_aw_ready),
        .dma_aw_addr(m_dma_aw_addr),.dma_aw_burst_words(m_dma_aw_words),
        .dma_w_valid(m_dma_w_valid),.dma_w_ready(m_dma_w_ready),
        .dma_w_data(m_dma_w_data),.dma_w_last(m_dma_w_last),
        .dma_b_valid(m_dma_b_valid),.dma_b_ready(m_dma_b_ready),.dma_b_error(m_dma_b_error),
        .completion_valid(m_completion_valid),.completion_ready(m_completion_ready),
        .completion_record(m_completion_record),
        .fault_valid(m_fault_valid),.fault_code(m_fault_code),.fault_opcode(m_fault_opcode),
        .fault_global_word_addr(m_fault_word_addr),.fault_bank(m_fault_bank),
        .fault_client(m_fault_client),.state_debug(debug_state),
        .tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(1'b1),
        .tile_ingress_payload(tile_ingress_payload),
        .tile_ingress_destination(tile_ingress_destination),.tile_ingress_last(tile_ingress_last),
        .ring_result_valid(ring_result_valid),.ring_result_ready(1'b1),.ring_result(ring_result),
        .host_dma_read_address_handshakes(read_addr_count),.host_dma_read_bytes(read_byte_count),
        .host_dma_write_address_handshakes(write_addr_count),.host_dma_write_bytes(write_byte_count),
        .host_initialization_preload_bytes(preload_bytes),
        .host_allowed_input_ingress_bytes(input_bytes),
        .host_final_output_egress_bytes(output_bytes),
        .host_forbidden_intermediate_bytes(forbidden_intermediate_bytes),
        .host_forbidden_kv_bytes(forbidden_kv_bytes),
        .host_traffic_counter_overflow(traffic_counter_overflow)
    );
endmodule
