// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
 // Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
 // No open-source or public redistribution license is granted. All rights reserved.
 // ORCUS v2 M11.4 — autonomous nine-state descriptor sequencer.
 // This controller owns the v2 host queue, operation dispatch, Rev 1.2
 // watchdog/fault policy and exactly-once completion FIFO. Datapath engines
 // are separate modules connected through the explicit ready/done/error ports.
module orcus_v2_sequencer #(
    parameter [255:0] OPCODE_ALLOW_MASK =
        ((256'd1 << 1) | (256'd1 << 2) | (256'd1 << 3) | (256'd1 << 4) |
         (256'd1 << 5) | (256'd1 << 6) | (256'd1 << 7) | (256'd1 << 8) |
         (256'd1 << 9) | (256'd1 << 10) | (256'd1 << 11) | (256'd1 << 12) | (256'd1 << 13) | (256'd1 << 14))
) (
    input  wire         clk,
    input  wire         rst,

    input  wire         host_valid,
    output wire         host_ready,
    input  wire [319:0] host_descriptor,
    output wire         host_error,

    output wire [319:0] engine_descriptor,
    output wire         weight_load_req,
    output wire         input_token_load_req,
    input  wire         weight_load_ready,
    input  wire         weight_load_done,
    input  wire         weight_load_error,
    input  wire         input_token_load_ready,
    input  wire         input_token_load_done,
    input  wire         input_token_load_error,
    output wire         compute_req,
    input  wire         compute_ready,
    input  wire         compute_done,
    input  wire         compute_error,
    output wire         ring_transfer_req,
    input  wire         ring_transfer_ready,
    input  wire         ring_transfer_done,
    input  wire         ring_transfer_error,
    output wire         softmax_req,
    input  wire         softmax_ready,
    input  wire         softmax_done,
    input  wire         softmax_error,
    output wire         rmsnorm_req,
    input  wire         rmsnorm_ready,
    input  wire         rmsnorm_done,
    input  wire         rmsnorm_error,
    output wire         kv_append_req,
    input  wire         kv_append_ready,
    input  wire         kv_append_done,
    input  wire         kv_append_error,
    output wire         kv_prefix_req,
    input  wire         kv_prefix_ready,
    input  wire         kv_prefix_done,
    input  wire         kv_prefix_error,
    output wire         output_writeback_req,
    input  wire         output_writeback_ready,
    input  wire         output_writeback_done,
    input  wire         output_writeback_error,
    output wire         postprocess_req,
    input  wire         postprocess_ready,
    input  wire         postprocess_done,
    input  wire         postprocess_error,
    input  wire [15:0]  engine_completed_units,

    input  wire [3:0]   collision_fault,
    input  wire [11:0]  fault_client_id,
    input  wire [71:0]  fault_address_bus,

    output wire         completion_valid,
    input  wire         completion_ready,
    output wire [63:0]  completion_record,

    output reg          fault_valid,
    output reg  [3:0]   fault_code,
    output reg  [7:0]   fault_opcode,
    output reg  [10:0]  fault_global_word_addr,
    output reg  [1:0]   fault_bank,
    output reg  [2:0]   fault_client,
    output wire [3:0]   state_debug
);
    localparam [3:0] ST_RESET        = 4'd0;
    localparam [3:0] ST_IDLE_FETCH   = 4'd1;
    localparam [3:0] ST_VALIDATE     = 4'd2;
    localparam [3:0] ST_DECODE       = 4'd3;
    localparam [3:0] ST_RESOURCE_WAIT = 4'd4;
    localparam [3:0] ST_ISSUE         = 4'd5;
    localparam [3:0] ST_EXEC_WAIT     = 4'd6;
    localparam [3:0] ST_RETIRE        = 4'd7;
    localparam [3:0] ST_ERROR         = 4'd8;

    localparam [7:0] OP_WEIGHT_LOAD = 8'h01;
    localparam [7:0] OP_COMPUTE = 8'h02;
    localparam [7:0] OP_RING_TRANSFER = 8'h03;
    localparam [7:0] OP_SOFTMAX = 8'h04;
    localparam [7:0] OP_RMSNORM = 8'h05;
    localparam [7:0] OP_KV_APPEND = 8'h06;
    localparam [7:0] OP_KV_PREFIX_READ = 8'h07;
    localparam [7:0] OP_OUTPUT_WRITEBACK = 8'h08;
    localparam [7:0] OP_REQUANTIZE_INT4 = 8'h09;
    localparam [7:0] OP_RESIDUAL_ADD_INT4 = 8'h0A;
    localparam [7:0] OP_ATTENTION_CONTEXT_MIX = 8'h0B;
    localparam [7:0] OP_INPUT_TOKEN_LOAD = 8'h0C;
    localparam [7:0] OP_INT4_FEATURE_ASSEMBLE = 8'h0D;
    localparam [7:0] OP_QK_SOFTMAX_STREAM = 8'h0E;

    reg [3:0] state;
    reg [319:0] active_descriptor;
    reg active_valid;
    reg [10:0] watchdog_count;
    reg [10:0] watchdog_limit;

    wire queue_host_ready;
    wire host_accept_enable = (state != ST_RESET) && (state != ST_ERROR) && !fault_valid;
    wire queue_command_valid;
    wire queue_command_ready;
    wire [319:0] queue_command_descriptor;
    wire [2:0] queue_occupancy;

    orcus_v2_descriptor_queue #(
        .OPCODE_ALLOW_MASK(OPCODE_ALLOW_MASK)
    ) descriptor_queue (
        .clk(clk),
        .rst(rst), .flush(state == ST_ERROR),
        .host_valid(host_valid && host_accept_enable),
        .host_ready(queue_host_ready),
        .host_descriptor(host_descriptor),
        .host_error(host_error),
        .command_valid(queue_command_valid),
        .command_ready(queue_command_ready),
        .command_descriptor(queue_command_descriptor),
        .occupancy(queue_occupancy)
    );

    wire [7:0] active_opcode = active_descriptor[7:0];
    wire [7:0] active_version = active_descriptor[15:8];
    wire [15:0] active_length = active_descriptor[35:20];
    wire [15:0] active_tag = active_descriptor[60:45];
    wire [2:0] active_flags = active_descriptor[63:61];

    reg selected_ready;
    reg selected_done;
    reg selected_error;
    always @* begin
        selected_ready = 1'b0;
        selected_done = 1'b0;
        selected_error = 1'b0;
        case (active_opcode)
            OP_WEIGHT_LOAD: begin
                selected_ready = weight_load_ready;
                selected_done = weight_load_done;
                selected_error = weight_load_error;
            end
            OP_INPUT_TOKEN_LOAD: begin
                selected_ready = input_token_load_ready;
                selected_done = input_token_load_done;
                selected_error = input_token_load_error;
            end
            OP_COMPUTE, OP_QK_SOFTMAX_STREAM: begin
                selected_ready = compute_ready;
                selected_done = compute_done;
                selected_error = compute_error;
            end
            OP_RING_TRANSFER: begin
                selected_ready = ring_transfer_ready;
                selected_done = ring_transfer_done;
                selected_error = ring_transfer_error;
            end
            OP_SOFTMAX: begin
                selected_ready = softmax_ready;
                selected_done = softmax_done;
                selected_error = softmax_error;
            end
            OP_RMSNORM: begin
                selected_ready = rmsnorm_ready;
                selected_done = rmsnorm_done;
                selected_error = rmsnorm_error;
            end
            OP_KV_APPEND: begin
                selected_ready = kv_append_ready;
                selected_done = kv_append_done;
                selected_error = kv_append_error;
            end
            OP_KV_PREFIX_READ: begin
                selected_ready = kv_prefix_ready;
                selected_done = kv_prefix_done;
                selected_error = kv_prefix_error;
            end
            OP_OUTPUT_WRITEBACK: begin
                selected_ready = output_writeback_ready;
                selected_done = output_writeback_done;
                selected_error = output_writeback_error;
            end
            OP_REQUANTIZE_INT4, OP_RESIDUAL_ADD_INT4, OP_ATTENTION_CONTEXT_MIX, OP_INT4_FEATURE_ASSEMBLE: begin
                selected_ready = postprocess_ready;
                selected_done = postprocess_done;
                selected_error = postprocess_error;
            end
            default: begin
                selected_ready = 1'b0;
                selected_done = 1'b0;
                selected_error = 1'b0;
            end
        endcase
    end

    assign host_ready = queue_host_ready && host_accept_enable;
    assign engine_descriptor = active_descriptor;
    assign weight_load_req = (state == ST_ISSUE) && (active_opcode == OP_WEIGHT_LOAD);
    assign input_token_load_req = (state == ST_ISSUE) && (active_opcode == OP_INPUT_TOKEN_LOAD);
    assign compute_req = (state == ST_ISSUE) && ((active_opcode == OP_COMPUTE) || (active_opcode == OP_QK_SOFTMAX_STREAM));
    assign ring_transfer_req = (state == ST_ISSUE) && (active_opcode == OP_RING_TRANSFER);
    assign softmax_req = (state == ST_ISSUE) && (active_opcode == OP_SOFTMAX);
    assign rmsnorm_req = (state == ST_ISSUE) && (active_opcode == OP_RMSNORM);
    assign kv_append_req = (state == ST_ISSUE) && (active_opcode == OP_KV_APPEND);
    assign kv_prefix_req = (state == ST_ISSUE) && (active_opcode == OP_KV_PREFIX_READ);
    assign output_writeback_req = (state == ST_ISSUE) && (active_opcode == OP_OUTPUT_WRITEBACK);
    assign postprocess_req = (state == ST_ISSUE) &&
        ((active_opcode == OP_REQUANTIZE_INT4) ||
         (active_opcode == OP_RESIDUAL_ADD_INT4) ||
         (active_opcode == OP_ATTENTION_CONTEXT_MIX) ||
         (active_opcode == OP_INT4_FEATURE_ASSEMBLE));

    assign queue_command_ready = (state == ST_IDLE_FETCH) && !fault_valid;
    assign state_debug = state;

    reg [63:0] completion_mem [0:3];
    reg [1:0] completion_wr_ptr, completion_rd_ptr;
    reg [2:0] completion_count;
    reg completion_pending;
    reg [63:0] pending_completion_record;
    wire completion_pop = completion_valid && completion_ready;
    wire completion_space = (completion_count < 3'd4) || completion_pop;
    wire completion_push = completion_pending && completion_space &&
                           ((state == ST_RETIRE) || (state == ST_ERROR));

    assign completion_valid = (completion_count != 0);
    assign completion_record = completion_mem[completion_rd_ptr];

    reg [1:0] collision_bank_select;
    reg [2:0] collision_client_select;
    reg [8:0] collision_address_select;
    always @* begin
        collision_bank_select = 2'd0;
        if (collision_fault[0]) collision_bank_select = 2'd0;
        else if (collision_fault[1]) collision_bank_select = 2'd1;
        else if (collision_fault[2]) collision_bank_select = 2'd2;
        else if (collision_fault[3]) collision_bank_select = 2'd3;

        collision_client_select = 3'd0;
        collision_address_select = 9'd0;
        case (collision_bank_select)
            2'd0: begin
                collision_client_select = fault_client_id[2:0];
                collision_address_select = fault_address_bus[8:0];
            end
            2'd1: begin
                collision_client_select = fault_client_id[5:3];
                collision_address_select = fault_address_bus[26:18];
            end
            2'd2: begin
                collision_client_select = fault_client_id[8:6];
                collision_address_select = fault_address_bus[44:36];
            end
            2'd3: begin
                collision_client_select = fault_client_id[11:9];
                collision_address_select = fault_address_bus[62:54];
            end
        endcase
    end

    integer unused_integer;
    always @(posedge clk) begin
        if (rst) begin
            state <= ST_RESET;
            active_descriptor <= 320'd0;
            active_valid <= 1'b0;
            watchdog_count <= 11'd0;
            watchdog_limit <= 11'd0;
            completion_wr_ptr <= 2'd0;
            completion_rd_ptr <= 2'd0;
            completion_count <= 3'd0;
            completion_pending <= 1'b0;
            pending_completion_record <= 64'd0;
            fault_valid <= 1'b0;
            fault_code <= 4'd0;
            fault_opcode <= 8'd0;
            fault_global_word_addr <= 11'd0;
            fault_bank <= 2'd0;
            fault_client <= 3'd0;
        end else begin
            // Completion FIFO is independent of execution progress. The head
            // record is stable until completion_valid && completion_ready.
            if (completion_pop)
                completion_rd_ptr <= completion_rd_ptr + 1'b1;
            if (completion_push) begin
                completion_mem[completion_wr_ptr] <= pending_completion_record;
                completion_wr_ptr <= completion_wr_ptr + 1'b1;
                completion_pending <= 1'b0;
            end
            case ({completion_push,completion_pop})
                2'b10: completion_count <= completion_count + 1'b1;
                2'b01: completion_count <= completion_count - 1'b1;
                default: completion_count <= completion_count;
            endcase

            // Global collision has priority over every normal state transition.
            if ((|collision_fault) && (state != ST_RESET) && (state != ST_ERROR)) begin
                if (!fault_valid) begin
                    fault_valid <= 1'b1;
                    fault_code <= 4'h1;
                    fault_opcode <= active_valid ? active_opcode : 8'd0;
                    fault_bank <= collision_bank_select;
                    fault_client <= collision_client_select;
                    fault_global_word_addr <= {collision_bank_select,collision_address_select};
                end
                if (active_valid) begin
                    pending_completion_record <= {
                        collision_client_select,
                        collision_bank_select,
                        {collision_bank_select,collision_address_select},
                        16'd0, 6'd1, 2'd2, active_opcode, active_tag
                    };
                    completion_pending <= 1'b1;
                end
                state <= ST_ERROR;
            end else begin
                case (state)
                    ST_RESET: begin
                        state <= ST_IDLE_FETCH;
                    end

                    ST_IDLE_FETCH: begin
                        if (queue_command_valid && queue_command_ready) begin
                            active_descriptor <= queue_command_descriptor;
                            active_valid <= 1'b1;
                            state <= ST_VALIDATE;
                        end
                    end

                    ST_VALIDATE: begin
                        if ((active_version != 8'd2) ||
                            (active_opcode < OP_WEIGHT_LOAD) ||
                            (active_opcode > OP_QK_SOFTMAX_STREAM) ||
                            (active_length == 0) ||
                            ((active_flags != 0) && (active_opcode != OP_ATTENTION_CONTEXT_MIX))) begin
                            pending_completion_record <= {
                                3'd0, 2'd0, 11'd0, 16'd0,
                                6'd6, 2'd1, active_opcode, active_tag
                            };
                            completion_pending <= 1'b1;
                            state <= ST_RETIRE;
                        end else begin
                            state <= ST_DECODE;
                        end
                    end

                    ST_DECODE: begin
                        if ((active_opcode == OP_COMPUTE) ||
                            (active_opcode == OP_SOFTMAX) ||
                            (active_opcode == OP_RMSNORM) ||
                            (active_opcode == OP_REQUANTIZE_INT4) ||
                            (active_opcode == OP_RESIDUAL_ADD_INT4) ||
                            (active_opcode == OP_ATTENTION_CONTEXT_MIX) ||
                            (active_opcode == OP_INT4_FEATURE_ASSEMBLE) ||
                            (active_opcode == OP_QK_SOFTMAX_STREAM))
                            watchdog_limit <= 11'd512;
                        else
                            watchdog_limit <= 11'd1024;
                        watchdog_count <= 11'd0;
                        state <= ST_RESOURCE_WAIT;
                    end

                    ST_RESOURCE_WAIT: begin
                        if (selected_ready)
                            state <= ST_ISSUE;
                    end

                    ST_ISSUE: begin
                        // Request and the complete descriptor remain stable
                        // until the selected engine accepts valid && ready.
                        if (selected_ready) begin
                            watchdog_count <= 11'd0;
                            state <= ST_EXEC_WAIT;
                        end
                    end

                    ST_EXEC_WAIT: begin
                        // An engine error wins over done; done wins over the
                        // watchdog on its Nth active edge (Rev 1.2 precedence).
                        if (selected_error) begin
                            if (!fault_valid) begin
                                fault_valid <= 1'b1;
                                fault_code <= 4'h3;
                                fault_opcode <= active_opcode;
                                fault_bank <= 2'd0;
                                fault_client <= 3'd0;
                                fault_global_word_addr <= 11'd0;
                            end
                            pending_completion_record <= {
                                3'd0, 2'd0, 11'd0, engine_completed_units,
                                ((active_opcode == OP_WEIGHT_LOAD) ||
                                 (active_opcode == OP_INPUT_TOKEN_LOAD) ||
                                 (active_opcode == OP_OUTPUT_WRITEBACK)) ? 6'd4 : 6'd5,
                                2'd2, active_opcode, active_tag
                            };
                            completion_pending <= 1'b1;
                            state <= ST_ERROR;
                        end else if (selected_done) begin
                            pending_completion_record <= {
                                3'd0, 2'd0, 11'd0, active_length,
                                6'd0, 2'd0, active_opcode, active_tag
                            };
                            completion_pending <= 1'b1;
                            state <= ST_RETIRE;
                        end else if (watchdog_count == (watchdog_limit - 1'b1)) begin
                            if (!fault_valid) begin
                                fault_valid <= 1'b1;
                                fault_code <= 4'h2;
                                fault_opcode <= active_opcode;
                                fault_bank <= 2'd0;
                                fault_client <= 3'd0;
                                fault_global_word_addr <= 11'd0;
                            end
                            pending_completion_record <= {
                                3'd0, 2'd0, 11'd0, engine_completed_units,
                                6'd2, 2'd2, active_opcode, active_tag
                            };
                            completion_pending <= 1'b1;
                            state <= ST_ERROR;
                        end else begin
                            watchdog_count <= watchdog_count + 1'b1;
                        end
                    end

                    ST_RETIRE: begin
                        if (completion_push) begin
                            active_valid <= 1'b0;
                            state <= ST_IDLE_FETCH;
                        end
                    end

                    ST_ERROR: begin
                        // Sticky until synchronous reset. A pending failure
                        // completion is retained until the completion FIFO can
                        // accept it; queued descriptors remain unissued.
                        if (completion_push)
                            active_valid <= 1'b0;
                    end

                    default: begin
                        if (!fault_valid) begin
                            fault_valid <= 1'b1;
                            fault_code <= 4'h3;
                            fault_opcode <= active_valid ? active_opcode : 8'd0;
                            fault_bank <= 2'd0;
                            fault_client <= 3'd0;
                            fault_global_word_addr <= 11'd0;
                        end
                        state <= ST_ERROR;
                    end
                endcase
            end
        end
    end
endmodule
