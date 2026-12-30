// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — bounded descriptor dispatcher with the frozen v2 descriptor opcode registry.
// Opcodes 1..8 are registered; unknown opcodes remain fail-closed. The registry
// assigns operation identities only; operation execution engines are integrated
// by the ORCUS v2 top-level and are not implied by this dispatch module.
module orcus_v2_microsequencer #(
    parameter [255:0] OPCODE_ALLOW_MASK = ((256'd1 << 1) | (256'd1 << 2) | (256'd1 << 3) | (256'd1 << 4) | (256'd1 << 5) | (256'd1 << 6) | (256'd1 << 7) | (256'd1 << 8))
) (
    input  wire        clk,
    input  wire        rst,
    input  wire        host_descriptor_valid,
    output wire        host_descriptor_ready,
    input  wire [319:0] host_descriptor,
    output wire        host_error,
    output wire        dispatch_valid,
    input  wire        dispatch_ready,
    output wire [319:0] dispatch_descriptor,
    output wire [2:0]  queued_descriptors,
    output wire        busy
);
    localparam [7:0] OP_WEIGHT_LOAD = 8'h01;
    localparam [7:0] OP_COMPUTE = 8'h02;
    localparam [7:0] OP_RING_TRANSFER = 8'h03;
    localparam [7:0] OP_SOFTMAX = 8'h04;
    localparam [7:0] OP_RMSNORM = 8'h05;
    localparam [7:0] OP_KV_APPEND = 8'h06;
    localparam [7:0] OP_KV_PREFIX_READ = 8'h07;
    localparam [7:0] OP_OUTPUT_WRITEBACK = 8'h08;

    wire queue_error;
    wire command_valid;
    wire [319:0] command_descriptor;

    orcus_v2_descriptor_queue #(.OPCODE_ALLOW_MASK(OPCODE_ALLOW_MASK)) descriptor_queue (
        .clk(clk), .rst(rst), .flush(1'b0),
        .host_valid(host_descriptor_valid),
        .host_ready(host_descriptor_ready),
        .host_descriptor(host_descriptor),
        .host_error(queue_error),
        .command_valid(command_valid),
        .command_ready(dispatch_ready),
        .command_descriptor(command_descriptor),
        .occupancy(queued_descriptors)
    );

    assign dispatch_valid = command_valid;
    assign dispatch_descriptor = command_descriptor;
    assign host_error = queue_error;
    assign busy = command_valid || (queued_descriptors != 0);
endmodule
