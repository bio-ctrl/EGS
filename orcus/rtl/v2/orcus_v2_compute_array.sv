// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11 — four-tile 2x2 signed-INT4 dot-product compute array.
// Request operands are captured on req && ready. The registered result and
// one-cycle done pulse are produced on the following rising edge.
module orcus_v2_compute_array_2x2 (
    input  wire         clk,
    input  wire         rst,
    input  wire         req,
    output wire         ready,
    output reg          done,
    input  wire [127:0] weights_packed,
    input  wire [127:0] activations_packed,
    output reg  [79:0]  accumulators_packed
);
    reg         busy;
    reg [127:0] weights_q;
    reg [127:0] activations_q;

    integer tile;
    integer lane;
    reg signed [3:0]  weight_lane;
    reg signed [3:0]  activation_lane;
    reg signed [7:0]  product;
    reg signed [19:0] accumulator;
    reg        [79:0] result_comb;

    assign ready = ~busy;

    // Preserve the existing signed-INT4 lane ordering and exact 20-bit
    // accumulator datapath. Each tile consumes eight packed INT4 products.
    always @* begin
        result_comb = 80'd0;
        weight_lane = 4'sd0;
        activation_lane = 4'sd0;
        product = 8'sd0;
        accumulator = 20'sd0;
        for (tile = 0; tile < 4; tile = tile + 1) begin
            accumulator = 20'sd0;
            for (lane = 0; lane < 8; lane = lane + 1) begin
                weight_lane =
                    $signed(weights_q[tile*32 + lane*4 +: 4]);
                activation_lane =
                    $signed(activations_q[tile*32 + lane*4 +: 4]);
                product = weight_lane * activation_lane;
                accumulator = accumulator +
                    {{12{product[7]}}, product};
            end
            result_comb[tile*20 +: 20] = accumulator;
        end
    end

    // Synchronous active-high reset. SRAM/data-path state is not involved.
    always @(posedge clk) begin
        if (rst) begin
            busy <= 1'b0;
            done <= 1'b0;
            weights_q <= 128'd0;
            activations_q <= 128'd0;
            accumulators_packed <= 80'd0;
        end else begin
            done <= 1'b0;
            if (!busy) begin
                if (req) begin
                    weights_q <= weights_packed;
                    activations_q <= activations_packed;
                    busy <= 1'b1;
                end
            end else begin
                accumulators_packed <= result_comb;
                done <= 1'b1;
                busy <= 1'b0;
            end
        end
    end
endmodule
