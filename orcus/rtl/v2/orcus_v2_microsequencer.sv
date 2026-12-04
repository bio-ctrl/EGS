// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — bounded autonomous descriptor dispatcher.
// This module queues and validates 64-bit descriptors, then presents them to
// local execution engines using a held-valid/ready handshake. Operation-specific
// DMA/compute execution is supplied by downstream engines and is not implemented
// by this dispatch shell. An empty opcode allow-mask fails closed by default.
module orcus_v2_microsequencer #(
    parameter [255:0] OPCODE_ALLOW_MASK = 256'd0
) (
    input  wire        clk,
    input  wire        rst,
    input  wire        host_descriptor_valid,
    output wire        host_descriptor_ready,
    input  wire [63:0] host_descriptor,
    output wire        host_error,
    output wire        dispatch_valid,
    input  wire        dispatch_ready,
    output wire [63:0] dispatch_descriptor,
    output wire [2:0]  queued_descriptors,
    output wire        busy
);
    wire queue_error;
    wire command_valid;
    wire [63:0] command_descriptor;

    orcus_v2_descriptor_queue #(.OPCODE_ALLOW_MASK(OPCODE_ALLOW_MASK)) descriptor_queue (
        .clk(clk), .rst(rst),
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
