// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
// No open-source or public redistribution license is granted. All rights reserved.
// ORCUS v2 M11.4 — SRAM/ring serializer and 80-bit result deserializer.
// Exactly one packet is active. The adapter does not interleave descriptors.
module orcus_v2_ring_bridge (
    input  wire         clk,
    input  wire         rst,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [319:0] descriptor,
    output reg          done,
    output reg          error,
    output reg  [15:0]  completed_units,

    output reg  [11:0]  rd_req,
    output reg  [107:0] rd_addr,
    input  wire [11:0]  rd_grant,
    input  wire [383:0] rd_client_data,

    output reg  [3:0]   local_valid,
    input  wire [3:0]   local_ready,
    output reg  [143:0] local_flit,
    input  wire [3:0]   tile_valid,
    output reg  [3:0]   tile_ready,
    input  wire [143:0] tile_flit,

    output wire         rx_valid,
    input  wire         rx_ready,
    output wire [31:0]  rx_payload,
    output wire [1:0]   rx_destination,
    output wire         rx_last,

    output reg          rx_result_valid,
    input  wire         rx_result_ready,
    output reg  [79:0]  rx_result
);
    localparam [3:0] S_IDLE       = 4'd0;
    localparam [3:0] S_READ_REQ   = 4'd1;
    localparam [3:0] S_READ_WAIT  = 4'd2;
    localparam [3:0] S_INJECT     = 4'd3;
    localparam [3:0] S_WAIT_RX    = 4'd4;
    localparam [3:0] S_RESULT_HOLD= 4'd5;

    reg [3:0] state;
    reg [8:0] source_base_row_q;
    reg [15:0] length_q;
    reg [15:0] flit_index_q;
    reg [1:0] inject_tile_q;
    reg [1:0] dest_tile_q;
    reg compute_mode_q;
    reg [35:0] flit_q;
    integer i;

    wire [62:0] source_end =
        {1'b0,descriptor[125:64]} + ({47'd0,descriptor[35:20]} << 2);
    wire [62:0] destination_end =
        {1'b0,descriptor[189:128]} + ({47'd0,descriptor[35:20]} << 2);
    wire destination_span_valid =
        (descriptor[191:190] == 2'b00) &&
        (descriptor[189:128] >= 2048) &&
        (descriptor[189:128][1:0] == 2'b00) &&
        (destination_end <= 63'd4096);
    wire [3:0] descriptor_tile_mask = descriptor[19:16];
    wire [31:0] read_word = rd_client_data[160 +: 32];
    wire [35:0] destination_flit =
        tile_flit[(dest_tile_q*36) +: 36];

    assign cmd_ready = (state == S_IDLE);
    assign rx_valid = (state == S_WAIT_RX) && !compute_mode_q &&
                      tile_valid[dest_tile_q];
    assign rx_payload = destination_flit[31:0];
    assign rx_destination = destination_flit[33:32];
    assign rx_last = destination_flit[34];

    always @* begin
        rd_req = 12'd0;
        rd_addr = 108'd0;
        if (state == S_READ_REQ) begin
            // DMA/status/output read client 2, Bank 1.
            rd_req[5] = 1'b1;
            rd_addr[45 +: 9] = source_base_row_q + flit_index_q[8:0];
        end

        local_valid = 4'd0;
        local_flit = 144'd0;
        if (state == S_INJECT) begin
            local_valid[inject_tile_q] = 1'b1;
            local_flit[inject_tile_q*36 +: 36] = flit_q;
        end

        tile_ready = 4'd0;
        if (state == S_WAIT_RX) begin
            for (i = 0; i < 4; i = i + 1) begin
                if (tile_valid[i]) begin
                    if (i == dest_tile_q)
                        tile_ready[i] = compute_mode_q ? 1'b1 : rx_ready;
                    else
                        tile_ready[i] = 1'b1;
                end
            end
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= S_IDLE;
            source_base_row_q <= 0;
            length_q <= 0;
            flit_index_q <= 0;
            inject_tile_q <= 0;
            dest_tile_q <= 0;
            compute_mode_q <= 0;
            flit_q <= 0;
            rx_result_valid <= 0;
            rx_result <= 0;
            done <= 0;
            error <= 0;
            completed_units <= 0;
        end else begin
            done <= 0;
            error <= 0;
            case (state)
                S_IDLE: begin
                    if (cmd_valid) begin
                        completed_units <= 0;
                        rx_result_valid <= 0;
                        rx_result <= 0;
                        if ((descriptor[7:0] != 8'h03) ||
                            (descriptor[15:8] != 8'd2) ||
                            (descriptor[35:20] == 0) ||
                            (descriptor[35:20] > 256) ||
                            (descriptor[63:61] != 0) ||
                            (descriptor[43:36] > 3) ||
                            (descriptor[127:126] != 2'b00) ||
                            (descriptor[65:64] != 0) ||
                            (descriptor[125:64] < 2048) ||
                            (source_end > 63'd4096) ||
                            (descriptor[255:192] != 64'd0) ||
                            (descriptor[44] && (descriptor[191:128] != 64'd0)) ||
                            (!descriptor[44] && (descriptor[191:128] != 64'd0) &&
                             !destination_span_valid) ||
                            (descriptor[319:256] != 64'd0) ||
                            !((descriptor_tile_mask == 4'b0001) ||
                              (descriptor_tile_mask == 4'b0010) ||
                              (descriptor_tile_mask == 4'b0100) ||
                              (descriptor_tile_mask == 4'b1000)) ||
                            (descriptor[44] && (descriptor[35:20] != 4))) begin
                            error <= 1'b1;
                            state <= S_IDLE;
                        end else begin
                            source_base_row_q <= descriptor[125:64] >> 2;
                            length_q <= descriptor[35:20];
                            flit_index_q <= 0;
                            dest_tile_q <= descriptor[43:36];
                            compute_mode_q <= descriptor[44];
                            case (descriptor_tile_mask)
                                4'b0001: inject_tile_q <= 0;
                                4'b0010: inject_tile_q <= 1;
                                4'b0100: inject_tile_q <= 2;
                                default: inject_tile_q <= 3;
                            endcase
                            state <= S_READ_REQ;
                        end
                    end
                end

                S_READ_REQ: begin
                    if (rd_grant[5])
                        state <= S_READ_WAIT;
                end

                S_READ_WAIT: begin
                    if (compute_mode_q &&
                        (read_word[31:20] !=
                         {12{read_word[19]}})) begin
                        error <= 1'b1;
                        state <= S_IDLE;
                    end else begin
                        flit_q <= {
                            1'b1,
                            (compute_mode_q ? (flit_index_q == 3) :
                             (flit_index_q == length_q - 1'b1)),
                            dest_tile_q,
                            read_word
                        };
                        state <= S_INJECT;
                    end
                end

                S_INJECT: begin
                    if (local_ready[inject_tile_q])
                        state <= S_WAIT_RX;
                end

                S_WAIT_RX: begin
                    if (|tile_valid) begin
                        if (tile_valid[dest_tile_q]) begin
                            if (tile_ready[dest_tile_q]) begin
                                if ((destination_flit[35] != 1'b1) ||
                                    (destination_flit[33:32] != dest_tile_q) ||
                                    (destination_flit[34] !=
                                     (compute_mode_q ? (flit_index_q == 3) :
                                      (flit_index_q == length_q - 1'b1))) ||
                                    (compute_mode_q &&
                                     (destination_flit[31:20] !=
                                      {12{destination_flit[19]}}))) begin
                                    error <= 1'b1;
                                    state <= S_IDLE;
                                end else begin
                                    completed_units <= completed_units + 1'b1;
                                    if (compute_mode_q) begin
                                        rx_result[flit_index_q*20 +: 20] <=
                                            destination_flit[19:0];
                                        if (flit_index_q == 3) begin
                                            rx_result_valid <= 1'b1;
                                            state <= S_RESULT_HOLD;
                                        end else begin
                                            flit_index_q <= flit_index_q + 1'b1;
                                            state <= S_READ_REQ;
                                        end
                                    end else if (flit_index_q == length_q - 1'b1) begin
                                        done <= 1'b1;
                                        state <= S_IDLE;
                                    end else begin
                                        flit_index_q <= flit_index_q + 1'b1;
                                        state <= S_READ_REQ;
                                    end
                                end
                            end
                        end else begin
                            // A packet arriving at a non-selected tile is a
                            // destination-integrity error; tile_ready drains it.
                            error <= 1'b1;
                            state <= S_IDLE;
                        end
                    end
                end

                S_RESULT_HOLD: begin
                    if (rx_result_valid && rx_result_ready) begin
                        rx_result_valid <= 1'b0;
                        done <= 1'b1;
                        state <= S_IDLE;
                    end
                end

                default: begin
                    error <= 1'b1;
                    state <= S_IDLE;
                end
            endcase
        end
    end
endmodule
