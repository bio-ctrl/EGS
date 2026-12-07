// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Rev 1.5.3 bounded SAT arithmetic invariant for Bank-1 ring staging.
// This proves the bounded address predicate only, not the sequential RTL.
module orcus_v2_ring_stager_bounds (
    input  wire [8:0] base_row,
    input  wire [8:0] length,
    input  wire [8:0] word_index,
    input  wire       write_request,
    output wire       proof_ok
);
    wire [9:0] end_row = {1'b0,base_row} + {1'b0,length};
    wire [9:0] write_row = {1'b0,base_row} + {1'b0,word_index};
    wire span_valid = (length != 0) && (end_row <= 10'd512);
    wire index_valid = (word_index < length);
    wire accepted_write = write_request && span_valid && index_valid;
    assign proof_ok = !accepted_write ||
                      (span_valid && index_valid &&
                       write_row >= {1'b0,base_row} &&
                       write_row < end_row &&
                       write_row < 10'd512);
endmodule
