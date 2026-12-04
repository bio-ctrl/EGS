// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.2 — four-node ready/valid activation ring.
// Each tile node has one registered holding slot. Transit traffic has priority
// over local injection. A one-bubble invariant (at most three occupied slots)
// prevents a completely full circular wait. Link ready is derived only from
// the next node's registered occupancy, avoiding a combinational ready loop.
module orcus_v2_activation_ring (
    input  wire         clk,
    input  wire         rst,
    input  wire [3:0]   local_valid,
    output wire [3:0]   local_ready,
    input  wire [143:0] local_flit,
    output wire [3:0]   tile_valid,
    input  wire [3:0]   tile_ready,
    output wire [143:0] tile_flit,
    output wire [3:0]   link_valid,
    output wire [143:0] link_flit,
    output wire [3:0]   link_ready
);
    reg [3:0] slot_valid;
    reg [35:0] slot_flit [0:3];
    wire [2:0] occupancy = {2'd0,slot_valid[0]} + {2'd0,slot_valid[1]} + {2'd0,slot_valid[2]} + {2'd0,slot_valid[3]};
    genvar tile;
    generate
        for (tile = 0; tile < 4; tile = tile + 1) begin : g_tile
            localparam PREV = (tile + 3) % 4;
            localparam NEXT = (tile + 1) % 4;
            localparam [1:0] TILE_ID = tile;
            wire [35:0] held_flit = slot_flit[tile];
            wire is_local = (held_flit[33:32] == TILE_ID);
            wire output_ready = is_local ? tile_ready[tile] : !slot_valid[NEXT];
            wire incoming_valid = link_valid[PREV];
            wire [35:0] incoming_flit = link_flit[PREV*36 +: 36];

            assign link_valid[tile] = slot_valid[tile] && !is_local;
            assign link_flit[tile*36 +: 36] = held_flit;
            assign link_ready[tile] = !slot_valid[NEXT];
            assign tile_valid[tile] = slot_valid[tile] && is_local;
            assign tile_flit[tile*36 +: 36] = held_flit;
            assign local_ready[tile] = !slot_valid[tile] && !incoming_valid && (occupancy < 3);

            always @(posedge clk) begin
                if (rst) begin
                    slot_valid[tile] <= 1'b0;
                    slot_flit[tile] <= 36'd0;
                end else if (slot_valid[tile] && output_ready) begin
                    slot_valid[tile] <= 1'b0;
                end else if (!slot_valid[tile]) begin
                    if (incoming_valid) begin
                        slot_valid[tile] <= 1'b1;
                        slot_flit[tile] <= incoming_flit;
                    end else if (local_valid[tile] && occupancy < 3) begin
                        slot_valid[tile] <= 1'b1;
                        slot_flit[tile] <= local_flit[tile*36 +: 36];
                    end
                end
            end
        end
    endgenerate
endmodule
