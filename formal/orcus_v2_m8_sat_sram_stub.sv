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
