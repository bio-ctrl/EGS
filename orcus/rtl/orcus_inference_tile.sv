// ORCUS M4.4 — integrated signed-INT4 inference tile.
// Reuses the validated M4.2 memories, M4.3 K-loop controller, and generated
// M3 Dadda cores without modifying their internals.
module orcus_inference_tile #(
    parameter integer LANES = 32,
    parameter integer ENABLE_EXTRA_OPERAND_PIPELINE = 0,
    parameter integer PARENT_VALIDATES_BOUNDS = 0
) (
    input  wire clk,
    input  wire reset, // synchronous active-high
    input  wire [$clog2(16384/(LANES*4))-1:0] wr_addr,
    input  wire a_we,
    input  wire b_we,
    input  wire [LANES*4-1:0] a_wdata,
    input  wire [LANES*4-1:0] b_wdata,
    input  wire start,
    input  wire [$clog2(16384/(LANES*4))-1:0] base_addr,
    input  wire [$clog2(16384/(LANES*4)+1)-1:0] k_length,
    output wire busy,
    output reg done,
    output reg result_valid,
    output reg signed [19:0] result_data
);
    localparam integer MEMORY_BITS = 16384;
    localparam integer WORD_WIDTH = LANES * 4;
    localparam integer DEPTH = MEMORY_BITS / WORD_WIDTH;
    localparam integer ADDR_WIDTH = $clog2(DEPTH);
    localparam integer K_WIDTH = $clog2(DEPTH + 1);
    localparam integer DOT_WIDTH = 8 + $clog2(LANES);
    localparam integer CORE_LATENCY =
        (LANES == 4) ? 6 :
        (LANES == 8) ? 8 :
        (LANES == 16) ? 10 : 11;
    // 32-lane DP16KD read-data -> first Dadda compressor path is marginal
    // at 100 MHz. Add one geometry-specific input register at this boundary.
    localparam integer CORE_INPUT_PIPELINE = (LANES == 32 || ENABLE_EXTRA_OPERAND_PIPELINE != 0) ? 1 : 0;

    wire mem_rd_en;
    wire [ADDR_WIDTH-1:0] mem_rd_addr;
    wire [WORD_WIDTH-1:0] a_rd_data, b_rd_data;
    wire [WORD_WIDTH-1:0] dadda_a_data, dadda_b_data;
    wire dadda_input_valid;
    wire first_tag, last_tag, valid_tag;
    wire pipeline_done;
    wire core_valid;
    wire signed [DOT_WIDTH-1:0] core_data;
    wire signed [19:0] core_data_ext =
        {{(20-DOT_WIDTH){core_data[DOT_WIDTH-1]}}, core_data};

    // The memory and controller register read data and tags on the same edge.
    // The Dadda core samples those registered values on the following edge.
    orcus_operand_scratchpads #(.LANES(LANES)) u_memories (
        .clk(clk), .wr_addr(wr_addr), .a_we(a_we), .b_we(b_we),
        .a_wdata(a_wdata), .b_wdata(b_wdata),
        .rd_en(mem_rd_en), .rd_addr(mem_rd_addr),
        .a_rd_data(a_rd_data), .b_rd_data(b_rd_data)
    );

    // For 32 lanes, stage the registered DP16KD outputs before the Dadda
    // compressor input. The valid bit is delayed with the same register so
    // data/tag association is unchanged. Other widths retain the original path.
    generate
        if (CORE_INPUT_PIPELINE != 0) begin : g_core_input_pipeline
            reg [WORD_WIDTH-1:0] a_data_q, b_data_q;
            reg valid_q;
            always @(posedge clk) begin
                if (reset) begin
                    a_data_q <= {WORD_WIDTH{1'b0}};
                    b_data_q <= {WORD_WIDTH{1'b0}};
                    valid_q  <= 1'b0;
                end else begin
                    a_data_q <= a_rd_data;
                    b_data_q <= b_rd_data;
                    valid_q  <= valid_tag;
                end
            end
            assign dadda_a_data = a_data_q;
            assign dadda_b_data = b_data_q;
            assign dadda_input_valid = valid_q;
        end else begin : g_core_input_direct
            assign dadda_a_data = a_rd_data;
            assign dadda_b_data = b_rd_data;
            assign dadda_input_valid = valid_tag;
        end
    endgenerate

    orcus_kloop_controller #(.LANES(LANES), .PARENT_VALIDATES_BOUNDS(PARENT_VALIDATES_BOUNDS)) u_controller (
        .clk(clk), .reset(reset), .start(start),
        .base_addr(base_addr), .k_length(k_length),
        .wr_addr(wr_addr), .a_we(a_we), .b_we(b_we),
        .pipeline_done(pipeline_done), .busy(busy),
        .rd_en(mem_rd_en), .rd_addr(mem_rd_addr),
        .first(first_tag), .last(last_tag), .valid(valid_tag)
    );

    // The Dadda generator has L reduction-register stages plus a separately
    // registered out_valid boundary. The accumulator samples its outputs on
    // the next edge. Include the optional 32-lane input register in tag depth.
    reg [CORE_LATENCY+CORE_INPUT_PIPELINE:0] tag_valid_pipe;
    reg [CORE_LATENCY+CORE_INPUT_PIPELINE:0] tag_first_pipe;
    reg [CORE_LATENCY+CORE_INPUT_PIPELINE:0] tag_last_pipe;

    always @(posedge clk) begin
        if (reset) begin
            tag_valid_pipe <= {(CORE_LATENCY+CORE_INPUT_PIPELINE+1){1'b0}};
            tag_first_pipe <= {(CORE_LATENCY+CORE_INPUT_PIPELINE+1){1'b0}};
            tag_last_pipe  <= {(CORE_LATENCY+CORE_INPUT_PIPELINE+1){1'b0}};
        end else begin
            tag_valid_pipe <= {tag_valid_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE-1:0], valid_tag};
            tag_first_pipe <= {tag_first_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE-1:0], first_tag};
            tag_last_pipe  <= {tag_last_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE-1:0], last_tag};
        end
    end

    generate
        if (LANES == 4) begin : g_dadda_4
            orcus_dadda_pipelined_4 u_core (
                .clk(clk), .reset(reset), .in_valid(dadda_input_valid),
                .out_valid(core_valid), .out_data(core_data),
                .a0(dadda_a_data[3:0]),  .b0(dadda_b_data[3:0]),
                .a1(dadda_a_data[7:4]),  .b1(dadda_b_data[7:4]),
                .a2(dadda_a_data[11:8]),  .b2(dadda_b_data[11:8]),
                .a3(dadda_a_data[15:12]),  .b3(dadda_b_data[15:12])
            );
        end else if (LANES == 8) begin : g_dadda_8
            orcus_dadda_pipelined_8 u_core (
                .clk(clk), .reset(reset), .in_valid(dadda_input_valid),
                .out_valid(core_valid), .out_data(core_data),
                .a0(dadda_a_data[3:0]), .b0(dadda_b_data[3:0]),
                .a1(dadda_a_data[7:4]), .b1(dadda_b_data[7:4]),
                .a2(dadda_a_data[11:8]), .b2(dadda_b_data[11:8]),
                .a3(dadda_a_data[15:12]), .b3(dadda_b_data[15:12]),
                .a4(dadda_a_data[19:16]),  .b4(dadda_b_data[19:16]),
                .a5(dadda_a_data[23:20]),  .b5(dadda_b_data[23:20]),
                .a6(dadda_a_data[27:24]),  .b6(dadda_b_data[27:24]),
                .a7(dadda_a_data[31:28]),  .b7(dadda_b_data[31:28])
            );
        end else if (LANES == 16) begin : g_dadda_16
            orcus_dadda_pipelined_16 u_core (
                .clk(clk), .reset(reset), .in_valid(dadda_input_valid),
                .out_valid(core_valid), .out_data(core_data),
                .a0(dadda_a_data[3:0]), .b0(dadda_b_data[3:0]),
                .a1(dadda_a_data[7:4]), .b1(dadda_b_data[7:4]),
                .a2(dadda_a_data[11:8]), .b2(dadda_b_data[11:8]),
                .a3(dadda_a_data[15:12]), .b3(dadda_b_data[15:12]),
                .a4(dadda_a_data[19:16]), .b4(dadda_b_data[19:16]),
                .a5(dadda_a_data[23:20]), .b5(dadda_b_data[23:20]),
                .a6(dadda_a_data[27:24]), .b6(dadda_b_data[27:24]),
                .a7(dadda_a_data[31:28]), .b7(dadda_b_data[31:28]),
                .a8(dadda_a_data[35:32]),  .b8(dadda_b_data[35:32]),
                .a9(dadda_a_data[39:36]),  .b9(dadda_b_data[39:36]),
                .a10(dadda_a_data[43:40]),  .b10(dadda_b_data[43:40]),
                .a11(dadda_a_data[47:44]),  .b11(dadda_b_data[47:44]),
                .a12(dadda_a_data[51:48]),  .b12(dadda_b_data[51:48]),
                .a13(dadda_a_data[55:52]),  .b13(dadda_b_data[55:52]),
                .a14(dadda_a_data[59:56]),  .b14(dadda_b_data[59:56]),
                .a15(dadda_a_data[63:60]),  .b15(dadda_b_data[63:60])
            );
        end else if (LANES == 32) begin : g_dadda_32
            orcus_dadda_pipelined_32 u_core (
                .clk(clk), .reset(reset), .in_valid(dadda_input_valid),
                .out_valid(core_valid), .out_data(core_data),
                .a0(dadda_a_data[3:0]), .b0(dadda_b_data[3:0]),
                .a1(dadda_a_data[7:4]), .b1(dadda_b_data[7:4]),
                .a2(dadda_a_data[11:8]), .b2(dadda_b_data[11:8]),
                .a3(dadda_a_data[15:12]), .b3(dadda_b_data[15:12]),
                .a4(dadda_a_data[19:16]), .b4(dadda_b_data[19:16]),
                .a5(dadda_a_data[23:20]), .b5(dadda_b_data[23:20]),
                .a6(dadda_a_data[27:24]), .b6(dadda_b_data[27:24]),
                .a7(dadda_a_data[31:28]), .b7(dadda_b_data[31:28]),
                .a8(dadda_a_data[35:32]), .b8(dadda_b_data[35:32]),
                .a9(dadda_a_data[39:36]), .b9(dadda_b_data[39:36]),
                .a10(dadda_a_data[43:40]), .b10(dadda_b_data[43:40]),
                .a11(dadda_a_data[47:44]), .b11(dadda_b_data[47:44]),
                .a12(dadda_a_data[51:48]), .b12(dadda_b_data[51:48]),
                .a13(dadda_a_data[55:52]), .b13(dadda_b_data[55:52]),
                .a14(dadda_a_data[59:56]), .b14(dadda_b_data[59:56]),
                .a15(dadda_a_data[63:60]), .b15(dadda_b_data[63:60]),
                .a16(dadda_a_data[67:64]),  .b16(dadda_b_data[67:64]),
                .a17(dadda_a_data[71:68]),  .b17(dadda_b_data[71:68]),
                .a18(dadda_a_data[75:72]),  .b18(dadda_b_data[75:72]),
                .a19(dadda_a_data[79:76]),  .b19(dadda_b_data[79:76]),
                .a20(dadda_a_data[83:80]),  .b20(dadda_b_data[83:80]),
                .a21(dadda_a_data[87:84]),  .b21(dadda_b_data[87:84]),
                .a22(dadda_a_data[91:88]),  .b22(dadda_b_data[91:88]),
                .a23(dadda_a_data[95:92]),  .b23(dadda_b_data[95:92]),
                .a24(dadda_a_data[99:96]),  .b24(dadda_b_data[99:96]),
                .a25(dadda_a_data[103:100]),  .b25(dadda_b_data[103:100]),
                .a26(dadda_a_data[107:104]),  .b26(dadda_b_data[107:104]),
                .a27(dadda_a_data[111:108]),  .b27(dadda_b_data[111:108]),
                .a28(dadda_a_data[115:112]),  .b28(dadda_b_data[115:112]),
                .a29(dadda_a_data[119:116]),  .b29(dadda_b_data[119:116]),
                .a30(dadda_a_data[123:120]),  .b30(dadda_b_data[123:120]),
                .a31(dadda_a_data[127:124]),  .b31(dadda_b_data[127:124])
            );
        end
    endgenerate

    wire final_tag_valid = tag_valid_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE] && core_valid;
    wire final_tag_first = tag_first_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE];
    wire final_tag_last  = tag_last_pipe[CORE_LATENCY+CORE_INPUT_PIPELINE];
    wire signed [19:0] accumulated_next =
        final_tag_first ? core_data_ext : (result_data + core_data_ext);

    // Controller completion and accumulator commit share the same edge.
    assign pipeline_done = final_tag_valid && final_tag_last;

    always @(posedge clk) begin
        if (reset) begin
            result_data  <= 20'sd0;
            result_valid <= 1'b0;
            done         <= 1'b0;
        end else begin
            result_valid <= 1'b0;
            done         <= 1'b0;
            if (final_tag_valid) begin
                if (final_tag_first)
                    result_data <= core_data_ext;
                else
                    result_data <= result_data + core_data_ext;

                if (final_tag_last) begin
                    result_valid <= 1'b1;
                    done <= 1'b1;
                    result_data <= accumulated_next;
                end
            end
        end
    end

`ifndef SYNTHESIS
    initial begin
        if (!(LANES == 4 || LANES == 8 || LANES == 16 || LANES == 32))
            $fatal(1, "ORCUS inference tile LANES must be 4, 8, 16, or 32");
        if (DEPTH * WORD_WIDTH != MEMORY_BITS)
            $fatal(1, "ORCUS inference tile must contain 16384 bits per operand");
        if (DOT_WIDTH > 20)
            $fatal(1, "ORCUS dot width cannot exceed 20-bit accumulator");
    end
`endif
endmodule
