// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — four-tile 2x2 signed-INT4 dot-product compute array.
// Each tile consumes one 8-lane weight word and one 8-lane activation word.
// Results are signed 20-bit values, sign-extended from exact INT4 products.
module orcus_v2_compute_array_2x2 (
    input  wire [127:0] weights_packed,
    input  wire [127:0] activations_packed,
    output reg  [79:0]  accumulators_packed
);
    integer tile, lane;
    reg signed [3:0] weight_lane;
    reg signed [3:0] activation_lane;
    reg signed [7:0] product;
    reg signed [19:0] accumulator;
    always @* begin
        accumulators_packed = 80'd0;
        weight_lane = 4'sd0;
        activation_lane = 4'sd0;
        product = 8'sd0;
        accumulator = 20'sd0;
        for (tile = 0; tile < 4; tile = tile + 1) begin
            accumulator = 20'sd0;
            for (lane = 0; lane < 8; lane = lane + 1) begin
                weight_lane = $signed(weights_packed[tile*32 + lane*4 +: 4]);
                activation_lane = $signed(activations_packed[tile*32 + lane*4 +: 4]);
                product = weight_lane * activation_lane;
                accumulator = accumulator + {{12{product[7]}}, product};
            end
            accumulators_packed[tile*20 +: 20] = accumulator;
        end
    end
endmodule
