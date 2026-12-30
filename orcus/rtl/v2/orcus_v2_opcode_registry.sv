// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — concrete descriptor opcode registry.
// Registry defines the accepted opcode identities and bit-mask only; it does
// not claim an execution engine until the top-level engine consumes the opcode.
module orcus_v2_opcode_registry (
    output wire [255:0] allow_mask
);
    localparam [7:0] OP_WEIGHT_LOAD = 8'h01;
    localparam [7:0] OP_COMPUTE = 8'h02;
    localparam [7:0] OP_RING_TRANSFER = 8'h03;
    localparam [7:0] OP_SOFTMAX = 8'h04;
    localparam [7:0] OP_RMSNORM = 8'h05;
    localparam [7:0] OP_KV_APPEND = 8'h06;
    localparam [7:0] OP_KV_PREFIX_READ = 8'h07;
    localparam [7:0] OP_OUTPUT_WRITEBACK = 8'h08;
    assign allow_mask = (256'd1 << OP_WEIGHT_LOAD)
                      | (256'd1 << OP_COMPUTE)
                      | (256'd1 << OP_RING_TRANSFER)
                      | (256'd1 << OP_SOFTMAX)
                      | (256'd1 << OP_RMSNORM)
                      | (256'd1 << OP_KV_APPEND)
                      | (256'd1 << OP_KV_PREFIX_READ)
                      | (256'd1 << OP_OUTPUT_WRITEBACK);
endmodule
