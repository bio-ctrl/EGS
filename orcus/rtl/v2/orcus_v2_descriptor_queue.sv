// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.3 — bounded 4-entry descriptor queue.
// Version-1 descriptor layout is frozen by M11.0. The opcode allow-mask is
// supplied by the integration layer; default all-zero mask fails closed until
// a reviewed opcode registry is established.
module orcus_v2_descriptor_queue #(
    parameter [255:0] OPCODE_ALLOW_MASK = 256'd0
) (
    input  wire        clk,
    input  wire        rst,
    input  wire        host_valid,
    output wire        host_ready,
    input  wire [63:0] host_descriptor,
    output reg         host_error,
    output wire        command_valid,
    input  wire        command_ready,
    output wire [63:0] command_descriptor,
    output wire [2:0]  occupancy
);
    reg [63:0] queue_mem [0:3];
    reg [1:0] wr_ptr, rd_ptr;
    reg [2:0] count;
    wire [7:0] opcode = host_descriptor[7:0];
    wire [10:0] src_addr = host_descriptor[18:8];
    wire [10:0] dst_addr = host_descriptor[29:19];
    wire [9:0] length = host_descriptor[39:30];
    wire [19:0] flags = host_descriptor[63:44];
    wire [11:0] src_end = {1'b0,src_addr} + {2'b0,length};
    wire [11:0] dst_end = {1'b0,dst_addr} + {2'b0,length};
    wire opcode_known = OPCODE_ALLOW_MASK[opcode];
    wire descriptor_valid = opcode_known && (length != 0) &&
                            (flags == 0) && (src_end <= 12'd2048) &&
                            (dst_end <= 12'd2048);
    wire push = host_valid && host_ready && descriptor_valid;
    wire pop = command_valid && command_ready;

    assign host_ready = (count < 3'd4);
    assign command_valid = (count != 0);
    assign command_descriptor = queue_mem[rd_ptr];
    assign occupancy = count;

    always @(posedge clk) begin
        if (rst) begin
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
