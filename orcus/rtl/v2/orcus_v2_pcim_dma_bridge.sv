// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// 32-bit ORCUS DMA to 512-bit AWS F2 PCIM AXI4 Master Bridge (F2-1).
module orcus_v2_pcim_dma_bridge #(
    parameter integer C_PCIM_ID_WIDTH   = 16,
    parameter integer C_PCIM_ADDR_WIDTH = 64,
    parameter integer C_PCIM_DATA_WIDTH = 512
)(
    input  wire                         clk,
    input  wire                         rst,

    input  wire                         dma_ar_valid,
    output reg                          dma_ar_ready,
    input  wire [61:0]                  dma_ar_addr,
    input  wire [4:0]                   dma_ar_burst_words,
    output reg                          dma_r_valid,
    input  wire                         dma_r_ready,
    output reg  [31:0]                  dma_r_data,
    output reg                          dma_r_last,
    output reg                          dma_r_error,

    input  wire                         dma_aw_valid,
    output reg                          dma_aw_ready,
    input  wire [61:0]                  dma_aw_addr,
    input  wire [4:0]                   dma_aw_burst_words,
    input  wire                         dma_w_valid,
    output reg                          dma_w_ready,
    input  wire [31:0]                  dma_w_data,
    input  wire                         dma_w_last,
    output reg                          dma_b_valid,
    input  wire                         dma_b_ready,
    output reg                          dma_b_error,

    output wire [C_PCIM_ID_WIDTH-1:0]   m_pcim_awid,
    output reg  [C_PCIM_ADDR_WIDTH-1:0] m_pcim_awaddr,
    output wire [7:0]                   m_pcim_awlen,
    output wire [2:0]                   m_pcim_awsize,
    output wire [1:0]                   m_pcim_awburst,
    output reg                          m_pcim_awvalid,
    input  wire                         m_pcim_awready,

    output reg  [C_PCIM_DATA_WIDTH-1:0] m_pcim_wdata,
    output reg  [C_PCIM_DATA_WIDTH/8-1:0] m_pcim_wstrb,
    output wire                         m_pcim_wlast,
    output reg                          m_pcim_wvalid,
    input  wire                         m_pcim_wready,

    input  wire [C_PCIM_ID_WIDTH-1:0]   m_pcim_bid,
    input  wire [1:0]                   m_pcim_bresp,
    input  wire                         m_pcim_bvalid,
    output reg                          m_pcim_bready,

    output wire [C_PCIM_ID_WIDTH-1:0]   m_pcim_arid,
    output reg  [C_PCIM_ADDR_WIDTH-1:0] m_pcim_araddr,
    output wire [7:0]                   m_pcim_arlen,
    output wire [2:0]                   m_pcim_arsize,
    output wire [1:0]                   m_pcim_arburst,
    output reg                          m_pcim_arvalid,
    input  wire                         m_pcim_arready,

    input  wire [C_PCIM_ID_WIDTH-1:0]   m_pcim_rid,
    input  wire [C_PCIM_DATA_WIDTH-1:0] m_pcim_rdata,
    input  wire [1:0]                   m_pcim_rresp,
    input  wire                         m_pcim_rlast,
    input  wire                         m_pcim_rvalid,
    output reg                          m_pcim_rready
);
    initial begin
        if (C_PCIM_ADDR_WIDTH < 62) $error("C_PCIM_ADDR_WIDTH must be >= 62");
        if (C_PCIM_DATA_WIDTH != 512) $error("AWS F2 PCIM datapath must be 512 bits");
    end

    assign m_pcim_awid    = {C_PCIM_ID_WIDTH{1'b0}};
    assign m_pcim_awlen   = 8'd0;
    assign m_pcim_awsize  = 3'b110;
    assign m_pcim_awburst = 2'b01;
    assign m_pcim_wlast   = 1'b1;

    assign m_pcim_arid    = {C_PCIM_ID_WIDTH{1'b0}};
    assign m_pcim_arlen   = 8'd0;
    assign m_pcim_arsize  = 3'b110;
    assign m_pcim_arburst = 2'b01;

    localparam [2:0] R_IDLE   = 3'd0,
                     R_AR     = 3'd1,
                     R_WAIT_R = 3'd2,
                     R_UNPACK = 3'd3,
                     R_DRAIN  = 3'd4;

    reg [2:0]   r_state;
    reg [3:0]   r_lane_idx;
    reg [4:0]   r_words_rem;
    reg [511:0] r_beat_buf;
    reg         r_err_latch;

    always @(posedge clk) begin
        if (rst) begin
            r_state        <= R_IDLE;
            dma_ar_ready   <= 1'b0;
            dma_r_valid    <= 1'b0;
            dma_r_data     <= 32'd0;
            dma_r_last     <= 1'b0;
            dma_r_error    <= 1'b0;
            m_pcim_araddr  <= {C_PCIM_ADDR_WIDTH{1'b0}};
            m_pcim_arvalid <= 1'b0;
            m_pcim_rready  <= 1'b0;
            r_lane_idx     <= 4'd0;
            r_words_rem    <= 5'd0;
            r_beat_buf     <= 512'd0;
            r_err_latch    <= 1'b0;
        end else begin
            case (r_state)
                R_IDLE: begin
                    dma_r_valid <= 1'b0;
                    dma_r_last  <= 1'b0;
                    dma_r_error <= 1'b0;
                    if (dma_ar_valid && !dma_ar_ready && (dma_ar_burst_words != 5'd0)) begin
                        dma_ar_ready   <= 1'b1;
                        m_pcim_araddr  <= {{(C_PCIM_ADDR_WIDTH-62){1'b0}}, dma_ar_addr[61:6], 6'd0};
                        r_lane_idx     <= dma_ar_addr[5:2];
                        r_words_rem    <= dma_ar_burst_words;
                        if (dma_ar_burst_words >
                            (5'd16 - {1'b0,dma_ar_addr[5:2]})) begin
                            // Reject a malformed request that would cross the
                            // 512-bit PCIM beat. Return error words locally so
                            // no out-of-range variable part-select is evaluated.
                            r_lane_idx     <= 4'd0;
                            r_beat_buf     <= 512'd0;
                            r_err_latch    <= 1'b1;
                            dma_r_data     <= 32'd0;
                            dma_r_last     <= (dma_ar_burst_words == 5'd1);
                            dma_r_error    <= 1'b1;
                            dma_r_valid    <= 1'b1;
                            r_state        <= R_UNPACK;
                        end else begin
                            m_pcim_arvalid <= 1'b1;
                            r_state        <= R_AR;
                        end
                    end else begin
                        dma_ar_ready <= 1'b0;
                    end
                end
                R_AR: begin
                    dma_ar_ready <= 1'b0;
                    if (m_pcim_arvalid && m_pcim_arready) begin
                        m_pcim_arvalid <= 1'b0;
                        m_pcim_rready  <= 1'b1;
                        r_state        <= R_WAIT_R;
                    end
                end
                R_WAIT_R: begin
                    if (m_pcim_rvalid && m_pcim_rready) begin
                        m_pcim_rready <= 1'b0;
                        r_beat_buf    <= m_pcim_rdata;
                        r_err_latch   <= (m_pcim_rresp != 2'b00) ||
                                         (m_pcim_rid != {C_PCIM_ID_WIDTH{1'b0}}) ||
                                         !m_pcim_rlast;
                        if (m_pcim_rlast) begin
                            dma_r_data    <= m_pcim_rdata[r_lane_idx*32 +: 32];
                            dma_r_last    <= (r_words_rem == 5'd1);
                            dma_r_error   <= (m_pcim_rresp != 2'b00) ||
                                             (m_pcim_rid != {C_PCIM_ID_WIDTH{1'b0}});
                            dma_r_valid   <= 1'b1;
                            m_pcim_rready <= 1'b0;
                            r_state       <= R_UNPACK;
                        end else begin
                            // Buffer the first beat and drain the malformed
                            // over-length response before exposing any DMA
                            // valid, preventing a duplicate consumer handshake.
                            dma_r_valid   <= 1'b0;
                            m_pcim_rready <= 1'b1;
                            r_state       <= R_DRAIN;
                        end
                    end
                end
                R_DRAIN: begin
                    if (m_pcim_rvalid && m_pcim_rready && m_pcim_rlast) begin
                        m_pcim_rready <= 1'b0;
                        dma_r_data    <= r_beat_buf[r_lane_idx*32 +: 32];
                        dma_r_last    <= (r_words_rem == 5'd1);
                        dma_r_error   <= 1'b1;
                        dma_r_valid   <= 1'b1;
                        r_state       <= R_UNPACK;
                    end
                end
                R_UNPACK: begin
                    dma_ar_ready <= 1'b0;
                    if (dma_r_valid && dma_r_ready) begin
                        if (r_words_rem == 5'd1) begin
                            dma_r_valid <= 1'b0;
                            dma_r_last  <= 1'b0;
                            dma_r_error <= 1'b0;
                            r_state     <= R_IDLE;
                        end else begin
                            r_words_rem <= r_words_rem - 5'd1;
                            r_lane_idx  <= r_lane_idx + 4'd1;
                            dma_r_data  <= r_beat_buf[(r_lane_idx + 4'd1)*32 +: 32];
                            dma_r_last  <= (r_words_rem == 5'd2);
                            dma_r_error <= r_err_latch;
                        end
                    end
                end
                default: r_state <= R_IDLE;
            endcase
        end
    end

    localparam [2:0] W_IDLE   = 3'd0,
                     W_PACK   = 3'd1,
                     W_ISSUE  = 3'd2,
                     W_WAIT_B = 3'd3,
                     W_RESP   = 3'd4;

    reg [2:0] w_state;
    reg [3:0] w_lane_idx;
    reg [4:0] w_words_rem;
    reg       aw_done;
    reg       w_done;
    reg       w_span_invalid;

    always @(posedge clk) begin
        if (rst) begin
            w_state        <= W_IDLE;
            dma_aw_ready   <= 1'b0;
            dma_w_ready    <= 1'b0;
            dma_b_valid    <= 1'b0;
            dma_b_error    <= 1'b0;
            m_pcim_awaddr  <= {C_PCIM_ADDR_WIDTH{1'b0}};
            m_pcim_awvalid <= 1'b0;
            m_pcim_wdata   <= 512'd0;
            m_pcim_wstrb   <= 64'd0;
            m_pcim_wvalid  <= 1'b0;
            m_pcim_bready  <= 1'b0;
            w_lane_idx     <= 4'd0;
            w_words_rem    <= 5'd0;
            aw_done        <= 1'b0;
            w_done         <= 1'b0;
            w_span_invalid <= 1'b0;
        end else begin
            case (w_state)
                W_IDLE: begin
                    dma_b_valid <= 1'b0;
                    dma_b_error <= 1'b0;
                    if (dma_aw_valid && !dma_aw_ready && (dma_aw_burst_words != 5'd0)) begin
                        dma_aw_ready  <= 1'b1;
                        m_pcim_awaddr <= {{(C_PCIM_ADDR_WIDTH-62){1'b0}}, dma_aw_addr[61:6], 6'd0};
                        w_lane_idx    <= dma_aw_addr[5:2];
                        w_words_rem   <= dma_aw_burst_words;
                        w_span_invalid <= (dma_aw_burst_words >
                            (5'd16 - {1'b0,dma_aw_addr[5:2]}));
                        m_pcim_wdata  <= 512'd0;
                        m_pcim_wstrb  <= 64'd0;
                        dma_w_ready   <= 1'b0;
                        w_state       <= W_PACK;
                    end else begin
                        dma_aw_ready <= 1'b0;
                    end
                end
                W_PACK: begin
                    dma_aw_ready <= 1'b0;
                    dma_w_ready  <= 1'b1;
                    if (dma_w_valid && dma_w_ready) begin
                        if (w_span_invalid) begin
                            // Drain the malformed DMA write without issuing a
                            // partial PCIM write to an adjacent 64-byte beat.
                            if (dma_w_last || (w_words_rem == 5'd1)) begin
                                dma_w_ready <= 1'b0;
                                dma_b_error <= 1'b1;
                                dma_b_valid <= 1'b1;
                                w_state     <= W_RESP;
                            end else begin
                                w_lane_idx  <= w_lane_idx + 4'd1;
                                w_words_rem <= w_words_rem - 5'd1;
                            end
                        end else if (dma_w_last != (w_words_rem == 5'd1)) begin
                            // The DMA source must terminate exactly at the
                            // advertised word count. Do not issue a partial
                            // or overlong 64-byte PCIM write on mismatch.
                            dma_w_ready <= 1'b0;
                            dma_b_error <= 1'b1;
                            dma_b_valid <= 1'b1;
                            w_state     <= W_RESP;
                        end else begin
                            m_pcim_wdata[w_lane_idx*32 +: 32] <= dma_w_data;
                            m_pcim_wstrb[w_lane_idx*4  +: 4]  <= 4'hF;
                            if (w_words_rem == 5'd1) begin
                                dma_w_ready    <= 1'b0;
                                m_pcim_awvalid <= 1'b1;
                                m_pcim_wvalid  <= 1'b1;
                                aw_done        <= 1'b0;
                                w_done         <= 1'b0;
                                w_state        <= W_ISSUE;
                            end else begin
                                w_lane_idx  <= w_lane_idx + 4'd1;
                                w_words_rem <= w_words_rem - 5'd1;
                            end
                        end
                    end
                end
                W_ISSUE: begin
                    if (m_pcim_awvalid && m_pcim_awready) begin
                        m_pcim_awvalid <= 1'b0;
                        aw_done        <= 1'b1;
                    end
                    if (m_pcim_wvalid && m_pcim_wready) begin
                        m_pcim_wvalid <= 1'b0;
                        w_done        <= 1'b1;
                    end
                    if ((aw_done || (m_pcim_awvalid && m_pcim_awready)) &&
                        (w_done  || (m_pcim_wvalid  && m_pcim_wready))) begin
                        m_pcim_bready <= 1'b1;
                        w_state       <= W_WAIT_B;
                    end
                end
                W_WAIT_B: begin
                    if (m_pcim_bvalid && m_pcim_bready) begin
                        m_pcim_bready <= 1'b0;
                        dma_b_error   <= (m_pcim_bresp != 2'b00) ||
                                         (m_pcim_bid != {C_PCIM_ID_WIDTH{1'b0}});
                        dma_b_valid   <= 1'b1;
                        w_state       <= W_RESP;
                    end
                end
                W_RESP: begin
                    if (dma_b_valid && dma_b_ready) begin
                        dma_b_valid <= 1'b0;
                        dma_b_error <= 1'b0;
                        w_state     <= W_IDLE;
                    end
                end
                default: w_state <= W_IDLE;
            endcase
        end
    end
endmodule
