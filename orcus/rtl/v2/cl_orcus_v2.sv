// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// AWS F2 Small Shell Custom Logic top, pinned to Small Shell 0x10212415.
// HDK dependency: cl_ports.vh and unused_ddr_template.inc from aws/aws-fpga
// commit c0671419010779e0ebcc136987ba2c8fd167b063 (Small Shell 0x10212415). This module is an RTL integration top; it is not
// an AFI or a claim of Vivado implementation / live F2 operation.
module cl_orcus_v2 #(
    // Values copied from the AWS CL_TEMPLATE development example.
    // Override with the product's authorized PCIe IDs before AFI registration.
    parameter [31:0] EGS_CL_SH_ID0 = 32'hF010_1D0F,
    parameter [31:0] EGS_CL_SH_ID1 = 32'h1D51_FEDC
) (
`include "cl_ports.vh"
);

    // All Shell/CL interfaces in this HDK contract are synchronous to clk_main_a0.
    wire rst_main_n_sync = rst_main_n; // Synchronous to clk_main_a0 per Shell contract.

    // The Small Shell design uses no external DDR in this first binding.
    // The official HDK include instantiates sh_ddr with DDR_PRESENT=0, connects
    // the physical pins, ties AXI inputs low, and acknowledges unused stats.
`include "unused_ddr_template.inc"

    localparam [31:0] REG_STATUS       = 32'h0000_0000;
    localparam [31:0] REG_DESC_SUBMIT  = 32'h0000_0004;
    localparam [31:0] REG_INIT_ADDR    = 32'h0000_0008;
    localparam [31:0] REG_INIT_DATA    = 32'h0000_000C;
    localparam [31:0] REG_COMPLETION_L = 32'h0000_0010;
    localparam [31:0] REG_COMPLETION_H = 32'h0000_0014;
    localparam [31:0] REG_FAULT_L      = 32'h0000_0018;
    localparam [31:0] REG_FAULT_H      = 32'h0000_001C;
    localparam [31:0] REG_CLEAR        = 32'h0000_0020;
    localparam [31:0] REG_FORBIDDEN_I  = 32'h0000_0024;
    localparam [31:0] REG_FORBIDDEN_KV = 32'h0000_0028;
    localparam [31:0] REG_TRAFFIC_OVF  = 32'h0000_002C;
    localparam [31:0] REG_DESC_MASK    = 32'h0000_0030;
    localparam [31:0] REG_DESC_BASE    = 32'h0000_0100;

    // ------------------------------------------------------------------------
    // AXI-Lite OCL BAR0 control aperture.
    //
    // Register map (32-bit, word-aligned):
    //   0x000 STATUS       [0] init ready [1] descriptor ready
    //                      [2] init pending [3] descriptor pending
    //                      [4] host error [5] sticky host error [6] fault valid
    //                      [10:7] sequencer debug state [11] IRQ awaiting ACK
    //                      [12] IRQ pending
    //   0x004 DESC_SUBMIT  write bit 0 after writing all ten words
    //   0x008 INIT_ADDR    local 11-bit word address
    //   0x00C INIT_DATA    write data; starts one initialization transfer
    //   0x010/0x014       last completion low/high
    //   0x018/0x01C       last fault low/high
    //   0x020 CLEAR        write bit 0 to clear sticky host-error status
    //   0x024             forbidden intermediate bytes low 32
    //   0x028             forbidden KV bytes low 32
    //   0x02C             traffic-counter overflow
    //   0x030             descriptor word-written mask [9:0]
    //   0x100..0x124      descriptor words 0..9 (least-significant first)
    //
    // AW and W are captured independently; BVALID is held until BREADY.
    // Descriptor and initialization payloads remain stable until accepted by
    // the ORCUS boundary adapter.
    // ------------------------------------------------------------------------
    reg [31:0] ocl_awaddr_q;
    reg [31:0] ocl_wdata_q;
    reg [3:0]  ocl_wstrb_q;
    reg        ocl_aw_pending_q;
    reg        ocl_w_pending_q;
    reg        ocl_bvalid_q;
    reg [1:0]  ocl_bresp_q;
    reg        ocl_rvalid_q;
    reg [1:0]  ocl_rresp_q;
    reg [31:0] ocl_rdata_q;

    reg [319:0] descriptor_q;
    reg [9:0]   descriptor_word_mask_q;
    reg         desc_valid_q;

    reg [10:0]  init_addr_q;
    reg [31:0]  init_data_q;
    reg         init_addr_valid_q;
    reg         init_valid_q;

    reg [63:0] completion_q;
    reg [63:0] fault_q;
    reg        host_error_sticky_q;

    wire desc_ready;
    wire host_error;
    wire init_ready;
    wire completion_valid;
    wire [63:0] completion_record;
    wire completion_ready = 1'b1;
    reg irq_pending_q;
    reg irq_wait_ack_q;
    reg fault_irq_seen_q;
    wire fault_valid;
    wire [3:0] fault_code;
    wire [7:0] fault_opcode;
    wire [10:0] fault_word_addr;
    wire [1:0] fault_bank;
    wire [2:0] fault_client;
    wire [3:0] debug_state;
    wire [63:0] forbidden_intermediate_bytes;
    wire [63:0] forbidden_kv_bytes;
    wire traffic_counter_overflow;

    // ------------------------------------------------------------------------
    // Shell identity, status, clock/reset, and unused output interfaces.
    // ------------------------------------------------------------------------
    assign cl_sh_flr_done     = 1'b1; // F2 currently does not support FLR.
    assign cl_sh_status0      = {19'd0, irq_pending_q, irq_wait_ack_q,
                                 debug_state, fault_valid, host_error_sticky_q,
                                 host_error, desc_valid_q, init_valid_q,
                                 desc_ready, init_ready};
    assign cl_sh_status1      = completion_q[31:0];
    assign cl_sh_status2      = completion_q[63:32];
    assign cl_sh_id0          = EGS_CL_SH_ID0;
    assign cl_sh_id1          = EGS_CL_SH_ID1;
    assign cl_sh_status_vled = {8'd0, debug_state, fault_code};
    assign cl_sh_dma_wr_full = 1'b0;
    assign cl_sh_dma_rd_full = 1'b0;


    assign cl_ocl_awready = !ocl_aw_pending_q && !ocl_bvalid_q;
    assign cl_ocl_wready  = !ocl_w_pending_q  && !ocl_bvalid_q;
    assign cl_ocl_bvalid  = ocl_bvalid_q;
    assign cl_ocl_bresp   = ocl_bresp_q;
    assign cl_ocl_arready = !ocl_rvalid_q;
    assign cl_ocl_rvalid  = ocl_rvalid_q;
    assign cl_ocl_rresp   = ocl_rresp_q;
    assign cl_ocl_rdata   = ocl_rdata_q;

    wire ocl_aw_fire = ocl_cl_awvalid && cl_ocl_awready;
    wire ocl_w_fire  = ocl_cl_wvalid  && cl_ocl_wready;
    wire ocl_ar_fire = ocl_cl_arvalid && cl_ocl_arready;

    wire [3:0] desc_write_index = (ocl_awaddr_q - REG_DESC_BASE) >> 2;

    always @(posedge clk_main_a0) begin
        if (!rst_main_n_sync) begin
            ocl_awaddr_q          <= 32'd0;
            ocl_wdata_q           <= 32'd0;
            ocl_wstrb_q           <= 4'd0;
            ocl_aw_pending_q      <= 1'b0;
            ocl_w_pending_q       <= 1'b0;
            ocl_bvalid_q          <= 1'b0;
            ocl_bresp_q           <= 2'b00;
            ocl_rvalid_q          <= 1'b0;
            ocl_rresp_q           <= 2'b00;
            ocl_rdata_q           <= 32'd0;
            descriptor_q         <= 320'd0;
            descriptor_word_mask_q <= 10'd0;
            desc_valid_q         <= 1'b0;
            init_addr_q          <= 11'd0;
            init_data_q          <= 32'd0;
            init_addr_valid_q    <= 1'b0;
            init_valid_q         <= 1'b0;
            completion_q         <= 64'd0;
            fault_q              <= 64'd0;
            host_error_sticky_q  <= 1'b0;
        end else begin
            if (ocl_aw_fire) begin
                ocl_awaddr_q     <= ocl_cl_awaddr;
                ocl_aw_pending_q <= 1'b1;
            end
            if (ocl_w_fire) begin
                ocl_wdata_q     <= ocl_cl_wdata;
                ocl_wstrb_q     <= ocl_cl_wstrb;
                ocl_w_pending_q <= 1'b1;
            end

            if (ocl_aw_pending_q && ocl_w_pending_q && !ocl_bvalid_q) begin
                ocl_aw_pending_q <= 1'b0;
                ocl_w_pending_q  <= 1'b0;
                ocl_bvalid_q     <= 1'b1;
                ocl_bresp_q      <= 2'b00;

                if ((ocl_awaddr_q[1:0] != 2'b00) || (ocl_wstrb_q != 4'hF)) begin
                    ocl_bresp_q <= 2'b10; // SLVERR: aligned full-word accesses only.
                end else if ((ocl_awaddr_q >= REG_DESC_BASE) &&
                             (ocl_awaddr_q < (REG_DESC_BASE + 32'd40))) begin
                    if (!desc_valid_q) begin
                        descriptor_q[desc_write_index*32 +: 32] <= ocl_wdata_q;
                        descriptor_word_mask_q[desc_write_index] <= 1'b1;
                    end else begin
                        ocl_bresp_q <= 2'b10;
                    end
                end else begin
                    case (ocl_awaddr_q)
                        REG_DESC_SUBMIT: begin
                            if ((ocl_wdata_q[0]) && !desc_valid_q &&
                                (descriptor_word_mask_q == 10'h3FF)) begin
                                desc_valid_q <= 1'b1;
                                descriptor_word_mask_q <= 10'd0;
                            end else begin
                                ocl_bresp_q <= 2'b10;
                            end
                        end
                        REG_INIT_ADDR: begin
                            if (!init_valid_q) begin
                                init_addr_q <= ocl_wdata_q[10:0];
                                init_addr_valid_q <= 1'b1;
                            end else begin
                                ocl_bresp_q <= 2'b10;
                            end
                        end
                        REG_INIT_DATA: begin
                            if (!init_valid_q && init_addr_valid_q) begin
                                init_data_q <= ocl_wdata_q;
                                init_valid_q <= 1'b1;
                            end else begin
                                ocl_bresp_q <= 2'b10;
                            end
                        end
                        REG_CLEAR: begin
                            if (ocl_wdata_q[0])
                                host_error_sticky_q <= 1'b0;
                        end
                        default: ocl_bresp_q <= 2'b10;
                    endcase
                end
            end

            if (desc_valid_q && desc_ready)
                desc_valid_q <= 1'b0;

            if (init_valid_q && init_ready) begin
                init_valid_q      <= 1'b0;
                init_addr_valid_q <= 1'b0;
            end

            if (host_error)
                host_error_sticky_q <= 1'b1;

            if (completion_valid)
                completion_q <= completion_record;

            if (fault_valid)
                fault_q <= {36'd0, fault_word_addr, fault_bank,
                            fault_client, fault_opcode, fault_code};

            if (ocl_bvalid_q && ocl_cl_bready)
                ocl_bvalid_q <= 1'b0;

            if (ocl_ar_fire) begin
                ocl_rvalid_q <= 1'b1;
                ocl_rresp_q  <= 2'b00;
                if (ocl_cl_araddr[1:0] != 2'b00) begin
                    ocl_rdata_q <= 32'd0;
                    ocl_rresp_q <= 2'b10;
                end else begin
                    case (ocl_cl_araddr)
                        REG_STATUS: begin
                            ocl_rdata_q <= {19'd0, irq_pending_q, irq_wait_ack_q,
                                            debug_state, fault_valid,
                                            host_error_sticky_q, host_error,
                                            desc_valid_q, init_valid_q,
                                            desc_ready, init_ready};
                        end
                        REG_COMPLETION_L: ocl_rdata_q <= completion_q[31:0];
                        REG_COMPLETION_H: ocl_rdata_q <= completion_q[63:32];
                        REG_FAULT_L:      ocl_rdata_q <= fault_q[31:0];
                        REG_FAULT_H:      ocl_rdata_q <= fault_q[63:32];
                        REG_FORBIDDEN_I:  ocl_rdata_q <= forbidden_intermediate_bytes[31:0];
                        REG_FORBIDDEN_KV: ocl_rdata_q <= forbidden_kv_bytes[31:0];
                        REG_TRAFFIC_OVF:  ocl_rdata_q <= {31'd0, traffic_counter_overflow};
                        REG_DESC_MASK:    ocl_rdata_q <= {22'd0, descriptor_word_mask_q};
                        default: begin
                            ocl_rdata_q <= 32'd0;
                            ocl_rresp_q <= 2'b10;
                        end
                    endcase
                end
            end

            if (ocl_rvalid_q && ocl_cl_rready)
                ocl_rvalid_q <= 1'b0;
        end
    end

    // Completion is captured locally; the ORCUS completion queue is drained
    // continuously so software-visible status cannot deadlock execution.

    // ------------------------------------------------------------------------
    // ORCUS boundary adapter and 32-bit DMA -> 512-bit PCIM bridge.
    // ------------------------------------------------------------------------
    wire desc_valid_to_core = desc_valid_q;
    wire [319:0] desc_data_to_core = descriptor_q;
    wire init_valid_to_core = init_valid_q;

    wire dma_ar_valid, dma_ar_ready;
    wire [61:0] dma_ar_addr;
    wire [4:0] dma_ar_words;
    wire dma_r_valid, dma_r_ready, dma_r_last, dma_r_error;
    wire [31:0] dma_r_data;
    wire dma_aw_valid, dma_aw_ready;
    wire [61:0] dma_aw_addr;
    wire [4:0] dma_aw_words;
    wire dma_w_valid, dma_w_ready, dma_w_last;
    wire [31:0] dma_w_data;
    wire dma_b_valid, dma_b_ready, dma_b_error;

    orcus_v2_aws_f2_cl u_orcus_boundary (
        .f2_clk(clk_main_a0),
        .f2_resetn(rst_main_n_sync),
        .s_desc_valid(desc_valid_to_core),
        .s_desc_ready(desc_ready),
        .m_host_error(host_error),
        .s_desc_data(desc_data_to_core),
        .s_init_valid(init_valid_to_core),
        .s_init_ready(init_ready),
        .s_init_word_addr(init_addr_q),
        .s_init_data(init_data_q),
        .m_dma_ar_valid(dma_ar_valid),
        .m_dma_ar_ready(dma_ar_ready),
        .m_dma_ar_addr(dma_ar_addr),
        .m_dma_ar_words(dma_ar_words),
        .m_dma_r_valid(dma_r_valid),
        .m_dma_r_ready(dma_r_ready),
        .m_dma_r_data(dma_r_data),
        .m_dma_r_last(dma_r_last),
        .m_dma_r_error(dma_r_error),
        .m_dma_aw_valid(dma_aw_valid),
        .m_dma_aw_ready(dma_aw_ready),
        .m_dma_aw_addr(dma_aw_addr),
        .m_dma_aw_words(dma_aw_words),
        .m_dma_w_valid(dma_w_valid),
        .m_dma_w_ready(dma_w_ready),
        .m_dma_w_data(dma_w_data),
        .m_dma_w_last(dma_w_last),
        .m_dma_b_valid(dma_b_valid),
        .m_dma_b_ready(dma_b_ready),
        .m_dma_b_error(dma_b_error),
        .m_completion_valid(completion_valid),
        .m_completion_ready(completion_ready),
        .m_completion_record(completion_record),
        .m_fault_valid(fault_valid),
        .m_fault_code(fault_code),
        .m_fault_opcode(fault_opcode),
        .m_fault_word_addr(fault_word_addr),
        .m_fault_bank(fault_bank),
        .m_fault_client(fault_client),
        .debug_state(debug_state),
        .forbidden_intermediate_bytes(forbidden_intermediate_bytes),
        .forbidden_kv_bytes(forbidden_kv_bytes),
        .traffic_counter_overflow(traffic_counter_overflow)
    );

    wire [15:0] pcim_awid, pcim_arid;
    wire [63:0] pcim_awaddr, pcim_araddr;
    wire [7:0] pcim_awlen, pcim_arlen;
    wire [2:0] pcim_awsize, pcim_arsize;
    wire [1:0] pcim_awburst, pcim_arburst;
    wire pcim_awvalid, pcim_wvalid, pcim_wlast, pcim_bready;
    wire [511:0] pcim_wdata;
    wire [63:0] pcim_wstrb;
    wire pcim_arvalid, pcim_rready;

    orcus_v2_pcim_dma_bridge #(
        .C_PCIM_ID_WIDTH(16),
        .C_PCIM_ADDR_WIDTH(64),
        .C_PCIM_DATA_WIDTH(512)
    ) u_pcim_bridge (
        .clk(clk_main_a0),
        .rst(!rst_main_n_sync),
        .dma_ar_valid(dma_ar_valid),
        .dma_ar_ready(dma_ar_ready),
        .dma_ar_addr(dma_ar_addr),
        .dma_ar_burst_words(dma_ar_words),
        .dma_r_valid(dma_r_valid),
        .dma_r_ready(dma_r_ready),
        .dma_r_data(dma_r_data),
        .dma_r_last(dma_r_last),
        .dma_r_error(dma_r_error),
        .dma_aw_valid(dma_aw_valid),
        .dma_aw_ready(dma_aw_ready),
        .dma_aw_addr(dma_aw_addr),
        .dma_aw_burst_words(dma_aw_words),
        .dma_w_valid(dma_w_valid),
        .dma_w_ready(dma_w_ready),
        .dma_w_data(dma_w_data),
        .dma_w_last(dma_w_last),
        .dma_b_valid(dma_b_valid),
        .dma_b_ready(dma_b_ready),
        .dma_b_error(dma_b_error),
        .m_pcim_awid(pcim_awid),
        .m_pcim_awaddr(pcim_awaddr),
        .m_pcim_awlen(pcim_awlen),
        .m_pcim_awsize(pcim_awsize),
        .m_pcim_awburst(pcim_awburst),
        .m_pcim_awvalid(pcim_awvalid),
        .m_pcim_awready(sh_cl_pcim_awready),
        .m_pcim_wdata(pcim_wdata),
        .m_pcim_wstrb(pcim_wstrb),
        .m_pcim_wlast(pcim_wlast),
        .m_pcim_wvalid(pcim_wvalid),
        .m_pcim_wready(sh_cl_pcim_wready),
        .m_pcim_bid(sh_cl_pcim_bid),
        .m_pcim_bresp(sh_cl_pcim_bresp),
        .m_pcim_bvalid(sh_cl_pcim_bvalid),
        .m_pcim_bready(pcim_bready),
        .m_pcim_arid(pcim_arid),
        .m_pcim_araddr(pcim_araddr),
        .m_pcim_arlen(pcim_arlen),
        .m_pcim_arsize(pcim_arsize),
        .m_pcim_arburst(pcim_arburst),
        .m_pcim_arvalid(pcim_arvalid),
        .m_pcim_arready(sh_cl_pcim_arready),
        .m_pcim_rid(sh_cl_pcim_rid),
        .m_pcim_rdata(sh_cl_pcim_rdata),
        .m_pcim_rresp(sh_cl_pcim_rresp),
        .m_pcim_rlast(sh_cl_pcim_rlast),
        .m_pcim_rvalid(sh_cl_pcim_rvalid),
        .m_pcim_rready(pcim_rready)
    );

    // AWS PCIM supports 64-byte beats; unsupported attributes are tied low.
    assign cl_sh_pcim_awid    = pcim_awid;
    assign cl_sh_pcim_awaddr  = pcim_awaddr;
    assign cl_sh_pcim_awlen   = pcim_awlen;
    assign cl_sh_pcim_awsize  = pcim_awsize;
    assign cl_sh_pcim_awburst = pcim_awburst;
    assign cl_sh_pcim_awcache = 4'd0;
    assign cl_sh_pcim_awlock  = 1'b0;
    assign cl_sh_pcim_awprot  = 3'd0;
    assign cl_sh_pcim_awqos   = 4'd0;
    assign cl_sh_pcim_awuser  = 55'd0;
    assign cl_sh_pcim_awvalid = pcim_awvalid;

    assign cl_sh_pcim_wid     = 16'd0;
    assign cl_sh_pcim_wdata   = pcim_wdata;
    assign cl_sh_pcim_wstrb   = pcim_wstrb;
    assign cl_sh_pcim_wlast   = pcim_wlast;
    assign cl_sh_pcim_wuser   = 64'd0;
    assign cl_sh_pcim_wvalid  = pcim_wvalid;
    assign cl_sh_pcim_bready  = pcim_bready;

    assign cl_sh_pcim_arid    = pcim_arid;
    assign cl_sh_pcim_araddr  = pcim_araddr;
    assign cl_sh_pcim_arlen   = pcim_arlen;
    assign cl_sh_pcim_arsize  = pcim_arsize;
    assign cl_sh_pcim_arburst = pcim_arburst;
    assign cl_sh_pcim_arcache = 4'd0;
    assign cl_sh_pcim_arlock  = 1'b0;
    assign cl_sh_pcim_arprot  = 3'd0;
    assign cl_sh_pcim_arqos   = 4'd0;
    assign cl_sh_pcim_aruser  = 55'd0;
    assign cl_sh_pcim_arvalid = pcim_arvalid;
    assign cl_sh_pcim_rready  = pcim_rready;

    // ------------------------------------------------------------------------
    // Interrupts: pulse one AppPF vector and wait for Shell acknowledgement.
    // ------------------------------------------------------------------------
    always @(posedge clk_main_a0) begin
        if (!rst_main_n_sync) begin
            irq_pending_q       <= 1'b0;
            irq_wait_ack_q      <= 1'b0;
            fault_irq_seen_q    <= 1'b0;
            cl_sh_apppf_irq_req <= 16'd0;
        end else begin
            cl_sh_apppf_irq_req <= 16'd0;
            if (sh_cl_apppf_irq_ack[0])
                irq_wait_ack_q <= 1'b0;

            if (!fault_valid)
                fault_irq_seen_q <= 1'b0;
            else
                fault_irq_seen_q <= 1'b1;

            if (completion_valid || (fault_valid && !fault_irq_seen_q))
                irq_pending_q <= 1'b1;

            if (irq_pending_q && !irq_wait_ack_q) begin
                cl_sh_apppf_irq_req[0] <= 1'b1;
                irq_wait_ack_q <= 1'b1;
                irq_pending_q <= (completion_valid || (fault_valid && !fault_irq_seen_q));
            end
        end
    end

    // ------------------------------------------------------------------------
    // PCIS is intentionally unused: this design accesses host memory through
    // PCIM and exposes control/status through OCL BAR0 only.
    // ------------------------------------------------------------------------
    always @* begin
        cl_sh_dma_pcis_awready = 1'b0;
        cl_sh_dma_pcis_wready  = 1'b0;
        cl_sh_dma_pcis_bid     = 16'd0;
        cl_sh_dma_pcis_bresp   = 2'b00;
        cl_sh_dma_pcis_bvalid  = 1'b0;
        cl_sh_dma_pcis_arready = 1'b0;
        cl_sh_dma_pcis_rid     = 16'd0;
        cl_sh_dma_pcis_rdata   = 512'd0;
        cl_sh_dma_pcis_rresp   = 2'b00;
        cl_sh_dma_pcis_rlast   = 1'b0;
        cl_sh_dma_pcis_ruser   = 64'd0;
        cl_sh_dma_pcis_rvalid  = 1'b0;
    end

    // ------------------------------------------------------------------------
    // SDA, HBM monitor, Virtual JTAG and direct PCIe pins are unused.
    // ------------------------------------------------------------------------
    always @* begin
        cl_sda_awready = 1'b0;
        cl_sda_wready  = 1'b0;
        cl_sda_bresp   = 2'b00;
        cl_sda_bvalid  = 1'b0;
        cl_sda_arready = 1'b0;
        cl_sda_rdata   = 32'd0;
        cl_sda_rresp   = 2'b00;
        cl_sda_rvalid  = 1'b0;

        hbm_apb_paddr_1   = 22'd0;
        hbm_apb_pprot_1   = 3'd0;
        hbm_apb_psel_1    = 1'b0;
        hbm_apb_penable_1 = 1'b0;
        hbm_apb_pwrite_1  = 1'b0;
        hbm_apb_pwdata_1  = 32'd0;
        hbm_apb_pstrb_1   = 4'd0;
        hbm_apb_pready_1  = 1'b0;
        hbm_apb_prdata_1  = 32'd0;
        hbm_apb_pslverr_1 = 1'b0;

        hbm_apb_paddr_0   = 22'd0;
        hbm_apb_pprot_0   = 3'd0;
        hbm_apb_psel_0    = 1'b0;
        hbm_apb_penable_0 = 1'b0;
        hbm_apb_pwrite_0  = 1'b0;
        hbm_apb_pwdata_0  = 32'd0;
        hbm_apb_pstrb_0   = 4'd0;
        hbm_apb_pready_0  = 1'b0;
        hbm_apb_prdata_0  = 32'd0;
        hbm_apb_pslverr_0 = 1'b0;

        tdo = 1'b0;
        PCIE_EP_TXP = 8'd0;
        PCIE_EP_TXN = 8'd0;
        PCIE_RP_PERSTN = 1'b0;
        PCIE_RP_TXP = 8'd0;
        PCIE_RP_TXN = 8'd0;
    end

endmodule
