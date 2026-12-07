// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
 // Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
 // No open-source or public redistribution license is granted. All rights reserved.
 // ORCUS v2 M11.4 — bounded four-entry, 320-bit Revision 1.3 descriptor queue.
 // A host submission is atomic on host_valid && host_ready. Invalid descriptors
 // are rejected before enqueue and cannot cause engine side effects.
module orcus_v2_descriptor_queue #(
    parameter [255:0] OPCODE_ALLOW_MASK = 256'h00000000000000000000000000003FFE
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         flush,
    input  wire         host_valid,
    output wire         host_ready,
    input  wire [319:0] host_descriptor,
    output reg          host_error,
    output wire         command_valid,
    input  wire         command_ready,
    output wire [319:0] command_descriptor,
    output wire [2:0]   occupancy
);
    reg [319:0] queue_mem [0:3];
    reg [1:0] wr_ptr, rd_ptr;
    reg [2:0] count;

    wire [7:0] opcode = host_descriptor[7:0];
    wire [7:0] version = host_descriptor[15:8];
    wire [3:0] tile_mask = host_descriptor[19:16];
    wire [15:0] length = host_descriptor[35:20];
    wire [7:0] op_arg0 = host_descriptor[43:36];
    wire op_arg1 = host_descriptor[44];
    wire [15:0] descriptor_tag = host_descriptor[60:45];
    wire [2:0] flags = host_descriptor[63:61];

    wire [63:0] slot0 = host_descriptor[127:64];
    wire [63:0] slot1 = host_descriptor[191:128];
    wire [63:0] slot2 = host_descriptor[255:192];
    wire [63:0] slot3 = host_descriptor[319:256];
    wire [1:0] space0 = slot0[63:62];
    wire [1:0] space1 = slot1[63:62];
    wire [1:0] space2 = slot2[63:62];
    wire [1:0] space3 = slot3[63:62];
    wire [61:0] addr0 = slot0[61:0];
    wire [61:0] addr1 = slot1[61:0];
    wire [61:0] addr2 = slot2[61:0];
    wire [61:0] addr3 = slot3[61:0];

    wire opcode_known = (opcode >= 8'h01) && (opcode <= 8'h0E) &&
                        OPCODE_ALLOW_MASK[opcode];
    wire slot3_zero = (slot3 == 64'd0);
    wire slot2_zero = (slot2 == 64'd0);
    wire slot1_zero = (slot1 == 64'd0);
    wire slot0_zero = (slot0 == 64'd0);
    wire [19:0] bytes_words = {length,2'b00};
    wire [19:0] bytes_krow = {length,4'b0000};
    wire [19:0] bytes_softmask = ((({4'd0,length} + 20'd31) >> 5) << 2);
    wire [19:0] bytes_packed_int4 = ((({4'd0,length} + 20'd7) >> 3) << 2);
    wire [19:0] bytes_context_values = {length,3'b000};
    wire [19:0] bytes_assemble_source = ((({15'd0,tile_mask} + {4'd0,length} + 20'd7) >> 3) << 2);
    wire [19:0] bytes_assemble_destination = ((({12'd0,op_arg0} + {4'd0,length} + 20'd7) >> 3) << 2);
    wire [19:0] bytes_context_output = ((({11'd0,context_feature_end} + 20'd7) >> 3) << 2);
    wire [4:0] qk_feature_count = {1'b0,op_arg0[3:0]} + 5'd1;
    wire [4:0] qk_feature_end = {1'b0,op_arg0[7:4]} + qk_feature_count;
    wire [19:0] bytes_qk_scores = {length,2'b00};
    wire [3:0] context_feature_offset = {flags, op_arg1};
    wire [8:0] context_feature_end = {5'd0, context_feature_offset} + {1'b0, op_arg0};

    function local_span;
        input [61:0] address;
        input [19:0] size_bytes;
        input [13:0] region_lo;
        input [13:0] region_hi;
        reg [62:0] end_address;
        begin
            end_address = {1'b0,address} + size_bytes;
            local_span = (address[1:0] == 2'b00) &&
                         (address >= region_lo) &&
                         (end_address <= region_hi);
        end
    endfunction

    function iova_span;
        input [61:0] address;
        input [19:0] size_bytes;
        reg [62:0] end_address;
        begin
            end_address = {1'b0,address} + size_bytes;
            iova_span = (address[1:0] == 2'b00) &&
                        (end_address <= 63'h4000000000000000);
        end
    endfunction

    function spans_overlap;
        input [61:0] a;
        input [19:0] a_size;
        input [61:0] b;
        input [19:0] b_size;
        reg [62:0] a_end, b_end;
        begin
            a_end = {1'b0,a} + a_size;
            b_end = {1'b0,b} + b_size;
            spans_overlap = ({1'b0,a} < b_end) && ({1'b0,b} < a_end);
        end
    endfunction

    reg semantic_valid;
    always @* begin
        semantic_valid = 1'b0;
        if ((version == 8'd2) && (length != 0) && ((flags == 0) || (opcode == 8'h0B)) && opcode_known) begin
            case (opcode)
                8'h01: semantic_valid =
                    (tile_mask != 0) && (op_arg0 == 0) && !op_arg1 &&
                    (length <= 144) && (space0 == 2'b01) && (space1 == 2'b00) &&
                    slot2_zero && slot3_zero &&
                    iova_span(addr0, bytes_words) &&
                    local_span(addr1, bytes_words, 14'd0, 14'd576);

                8'h02: semantic_valid = !op_arg1 ?
                    ((tile_mask != 0) && (op_arg0 == 0) &&
                     (length <= 36) && (space0 == 2'b00) &&
                     (space1 == 2'b00) && (space2 == 2'b00) && slot3_zero &&
                     local_span(addr0, bytes_krow, 14'd0, 14'd576) &&
                     local_span(addr1, bytes_krow, 14'd2048, 14'd4096) &&
                     local_span(addr2, 20'd16, 14'd2048, 14'd4096) &&
                     !spans_overlap(addr1, bytes_krow, addr2, 20'd16)) :
                    ((tile_mask != 0) && (length <= 256) &&
                     (qk_feature_end <= 5'd16) &&
                     (space0 == 2'b00) && (space1 == 2'b00) &&
                     (space2 == 2'b00) && (space3 == 2'b00) &&
                     local_span(addr0, 20'd8, 14'd2048, 14'd4096) &&
                     local_span(addr1, bytes_context_values, 14'd4096, 14'd6144) &&
                     (addr1[2:0] == 3'b000) &&
                     local_span(addr2, bytes_qk_scores, 14'd2048, 14'd4096) &&
                     local_span(addr3, 20'd4, 14'd2048, 14'd4096) &&
                     !spans_overlap(addr0, 20'd8, addr2, bytes_qk_scores) &&
                     !spans_overlap(addr0, 20'd8, addr3, 20'd4) &&
                     !spans_overlap(addr2, bytes_qk_scores, addr3, 20'd4));

                8'h0E: semantic_valid =
                    (tile_mask != 0) && op_arg1 && (length <= 256) &&
                    (qk_feature_end <= 5'd16) && (space0 == 2'b00) &&
                    (space1 == 2'b00) && (space2 == 2'b00) &&
                    (space3 == 2'b00) &&
                    local_span(addr0, 20'd8, 14'd2048, 14'd3072) &&
                    local_span(addr1, bytes_context_values, 14'd4096, 14'd6144) &&
                    (addr1[2:0] == 3'b000) &&
                    local_span(addr2, bytes_packed_int4, 14'd2048, 14'd3072) &&
                    local_span(addr3, 20'd4, 14'd2048, 14'd3072) &&
                    !spans_overlap(addr0, 20'd8, addr2, bytes_packed_int4) &&
                    !spans_overlap(addr0, 20'd8, addr3, 20'd4) &&
                    !spans_overlap(addr2, bytes_packed_int4, addr3, 20'd4);

                8'h03: semantic_valid =
                    ((tile_mask == 4'b0001) || (tile_mask == 4'b0010) ||
                     (tile_mask == 4'b0100) || (tile_mask == 4'b1000)) &&
                    (op_arg0 <= 3) && (length <= 256) &&
                    (space0 == 2'b00) && (space1 == 2'b00) &&
                    slot2_zero && slot3_zero &&
                    local_span(addr0, bytes_words, 14'd2048, 14'd4096) &&
                    (!op_arg1 || ((length == 4) && slot1_zero)) &&
                    (slot1_zero ||
                     (local_span(addr1, bytes_words, 14'd2048, 14'd4096) &&
                      !spans_overlap(addr0, bytes_words, addr1, bytes_words)));

                8'h04: semantic_valid =
                    (tile_mask == 0) && (op_arg0 == 0) &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space2 == 2'b00) && slot3_zero &&
                    local_span(addr0, bytes_words, 14'd2048, 14'd4096) &&
                    local_span(addr2, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    ((op_arg1 == 1) ?
                        (slot1_zero && (addr2 == addr0)) :
                        ((space1 == 2'b00) &&
                         local_span(addr1, bytes_softmask, 14'd2048, 14'd4096) &&
                         !spans_overlap(addr0, bytes_words, addr1, bytes_softmask) &&
                         !spans_overlap(addr0, bytes_words, addr2, bytes_packed_int4) &&
                         !spans_overlap(addr1, bytes_softmask, addr2, bytes_packed_int4)));

                8'h05: semantic_valid =
                    (tile_mask == 0) && (op_arg0 == 0) && !op_arg1 &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space1 == 2'b00) && (space2 == 2'b00) && slot3_zero &&
                    local_span(addr0, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    local_span(addr1, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    local_span(addr2, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, bytes_packed_int4, addr1, bytes_packed_int4) &&
                    !spans_overlap(addr0, bytes_packed_int4, addr2, bytes_packed_int4) &&
                    !spans_overlap(addr1, bytes_packed_int4, addr2, bytes_packed_int4);

                8'h06: semantic_valid =
                    (tile_mask == 0) && !op_arg1 && (length == 2) &&
                    (space0 == 2'b00) && (space1 == 2'b00) &&
                    slot2_zero && slot3_zero &&
                    local_span(addr0, 20'd8, 14'd2048, 14'd4096) &&
                    local_span(addr1, 20'd8, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, 20'd8, addr1, 20'd8);

                8'h07: semantic_valid =
                    (tile_mask == 0) && (length == 1) &&
                    (space0 == 2'b00) && (space1 == 2'b00) &&
                    slot2_zero && slot3_zero &&
                    local_span(addr0, 20'd4, 14'd2048, 14'd4096) &&
                    local_span(addr1, 20'd4, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, 20'd4, addr1, 20'd4);

                8'h08: semantic_valid =
                    (tile_mask == 0) && (op_arg0 == 0) && !op_arg1 &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space1 == 2'b01) && slot2_zero && slot3_zero &&
                    local_span(addr0, bytes_words, 14'd2048, 14'd4096) &&
                    iova_span(addr1, bytes_words);

                8'h09: semantic_valid =
                    (tile_mask == 0) && (op_arg0 <= 1) && !op_arg1 &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space1 == 2'b00) && (space2 == 2'b00) && slot3_zero &&
                    local_span(addr0, bytes_words, 14'd2048, 14'd4096) &&
                    local_span(addr1, 20'd16, 14'd2048, 14'd4096) &&
                    local_span(addr2, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, bytes_words, addr1, 20'd16) &&
                    !spans_overlap(addr0, bytes_words, addr2, bytes_packed_int4) &&
                    !spans_overlap(addr1, 20'd16, addr2, bytes_packed_int4);

                8'h0A: semantic_valid =
                    (tile_mask == 0) && (op_arg0 == 0) && !op_arg1 &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space1 == 2'b00) && (space2 == 2'b00) && slot3_zero &&
                    local_span(addr0, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    local_span(addr1, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    local_span(addr2, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, bytes_packed_int4, addr1, bytes_packed_int4) &&
                    !spans_overlap(addr0, bytes_packed_int4, addr2, bytes_packed_int4) &&
                    !spans_overlap(addr1, bytes_packed_int4, addr2, bytes_packed_int4);

                8'h0B: semantic_valid =
                    (tile_mask == 0) && (op_arg0 >= 1) && (op_arg0 <= 16) &&
                    (context_feature_end <= 9'd16) &&
                    (length <= 256) && (space0 == 2'b00) &&
                    (space1 == 2'b00) && (space2 == 2'b00) && slot3_zero &&
                    local_span(addr0, bytes_packed_int4, 14'd2048, 14'd4096) &&
                    (addr1[2:0] == 3'b000) &&
                    local_span(addr1, bytes_context_values, 14'd6144, 14'd8192) &&
                    local_span(addr2, bytes_context_output, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, bytes_packed_int4, addr2, bytes_context_output);


                8'h0C: semantic_valid =
                    (tile_mask == 0) && (op_arg0 == 0) && !op_arg1 &&
                    (length <= 512) && (space0 == 2'b01) &&
                    (space1 == 2'b00) && slot2_zero && slot3_zero &&
                    iova_span(addr0, bytes_words) &&
                    local_span(addr1, bytes_words, 14'd2048, 14'd4096);

                8'h0D: semantic_valid =
                    (length >= 1) && (length <= 16) &&
                    (op_arg0 <= 15) && !op_arg1 && (flags == 0) &&
                    ({1'b0,tile_mask} + length <= 5'd16) &&
                    ({1'b0,op_arg0[3:0]} + length <= 5'd16) &&
                    (op_arg0[7:4] == 0) &&
                    (space0 == 2'b00) && (space1 == 2'b00) &&
                    slot2_zero && slot3_zero &&
                    local_span(addr0, bytes_assemble_source, 14'd2048, 14'd4096) &&
                    local_span(addr1, bytes_assemble_destination, 14'd2048, 14'd4096) &&
                    !spans_overlap(addr0, bytes_assemble_source,
                                   addr1, bytes_assemble_destination);

                default: semantic_valid = 1'b0;
            endcase
        end
    end

    wire descriptor_valid = semantic_valid;
    wire push = host_valid && host_ready && descriptor_valid;
    wire pop = command_valid && command_ready;

    assign host_ready = (count < 3'd4);
    assign command_valid = (count != 0);
    assign command_descriptor = queue_mem[rd_ptr];
    assign occupancy = count;

    always @(posedge clk) begin
        if (rst || flush) begin
            wr_ptr <= 0;
            rd_ptr <= 0;
            count <= 0;
            host_error <= 0;
        end else begin
            host_error <= host_valid && host_ready && !descriptor_valid;
            if (push) begin
                queue_mem[wr_ptr] <= host_descriptor;
                wr_ptr <= wr_ptr + 1'b1;
            end
            if (pop)
                rd_ptr <= rd_ptr + 1'b1;
            case ({push,pop})
                2'b10: count <= count + 1'b1;
                2'b01: count <= count - 1'b1;
                default: count <= count;
            endcase
        end
    end
endmodule
