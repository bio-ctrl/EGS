// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.0 bounded-width proof harness.
// The descriptor length is 10 bits (0..1023); operands are signed INT4.
// This proves conservative mathematical bounds, not a full datapath equivalence.
module orcus_v2_accumulator_bounds (
    input wire [9:0] reduction_length,
    output wire proof_ok
);
    wire signed [31:0] length_signed = $signed({1'b0,reduction_length});
    wire signed [31:0] mac_max_bound = length_signed * 32'sd64;
    wire signed [31:0] mac_min_bound = length_signed * -32'sd56;
    wire [31:0] rms_squares_bound = {22'd0,reduction_length} * 32'd64;

    // Pure combinational proof predicate: no unsupported $assert/$check cells.
    // Yosys proves proof_ok is 1 for every possible 10-bit input value.
    assign proof_ok = (mac_max_bound <= 32'sd524287)
                   && (mac_min_bound >= -32'sd524288)
                   && (rms_squares_bound < 32'd16777216);
endmodule
