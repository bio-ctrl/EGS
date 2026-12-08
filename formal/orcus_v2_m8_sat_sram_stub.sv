`ifdef ORCUS_M8_SAT_SRAM_STUB
// Formal abstraction only: replaces physical SRAM arbitration/storage in bounded top-level control proofs.
// Full SRAM/data-path behavior is exercised by tests/test_orcus_v2_m8_top_matrix.py.
module orcus_v2_sram_kv (
    input wire clk, input wire rst,
    input wire [7:0] wr_req, input wire [71:0] wr_addr, input wire [255:0] wr_data,
    output wire [7:0] wr_grant,
    input wire [11:0] rd_req, input wire [107:0] rd_addr,
    output wire [11:0] rd_grant, output wire [383:0] rd_client_data,
    input wire krow_lock_req, output wire krow_lock_grant,
    input wire krow_lock_release, input wire krow_req, input wire [7:0] krow_index,
    output wire krow_ready, output wire krow_valid, output wire [63:0] krow_data,
    input wire vrow_lock_req, output wire vrow_lock_grant,
    input wire vrow_lock_release, input wire vrow_req, input wire [7:0] vrow_index,
    output wire vrow_ready, output wire vrow_valid, output wire [63:0] vrow_data,
    output wire [3:0] collision_fault, output wire [11:0] fault_client_id,
    output wire [71:0] fault_address_bus
);
    (* anyseq *) reg [383:0] rd_any;
    (* anyseq *) reg [63:0] krow_any;
    (* anyseq *) reg [63:0] vrow_any;
    assign wr_grant = wr_req;
    assign rd_grant = rd_req;
    assign rd_client_data = rd_any;
    assign krow_lock_grant = krow_lock_req;
    assign krow_ready = krow_req;
    assign krow_valid = krow_req;
    assign krow_data = krow_any;
    assign vrow_lock_grant = vrow_lock_req;
    assign vrow_ready = vrow_req;
    assign vrow_valid = vrow_req;
    assign vrow_data = vrow_any;
    assign collision_fault = 4'd0;
    assign fault_client_id = 12'd0;
    assign fault_address_bus = 72'd0;
endmodule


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
    output wire         krow_range_valid,
    input  wire [7:0]   vrow_base_index,
    input  wire [8:0]   vrow_count,
    output wire         vrow_range_valid,
    output wire         append_done,
    input  wire         prefix_req_valid,
    output wire         prefix_req_ready,
    input  wire [7:0]   prefix_token_index,
    input  wire         prefix_half,
    output wire         prefix_out_valid,
    output wire [31:0]  prefix_k_word,
    output wire [31:0]  prefix_v_word,
    output wire [7:0]   wr_req,
    output wire [71:0]  wr_addr,
    output wire [255:0] wr_data,
    input  wire [7:0]   wr_grant,
    output wire [11:0]  rd_req,
    output wire [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data
);
    (* anyseq *) reg [31:0] k_any;
    (* anyseq *) reg [31:0] v_any;
    assign append_ready = !vrow_lock_pending && !krow_lock_pending;
    assign krow_range_valid = 1'b1;
    assign vrow_range_valid = 1'b1;
    assign append_done = append_valid && append_ready;
    assign prefix_req_ready = 1'b1;
    assign prefix_out_valid = prefix_req_valid;
    assign prefix_k_word = k_any;
    assign prefix_v_word = v_any;
    assign wr_req = 8'd0;
    assign wr_addr = 72'd0;
    assign wr_data = 256'd0;
    assign rd_req = 12'd0;
    assign rd_addr = 108'd0;
endmodule
`endif
