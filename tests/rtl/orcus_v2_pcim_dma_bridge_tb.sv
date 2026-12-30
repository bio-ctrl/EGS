`timescale 1ns/1ps

module orcus_v2_pcim_dma_bridge_tb;
    reg clk = 1'b0;
    always #5 clk = ~clk;

    reg rst = 1'b1;

    // ORCUS 32-bit DMA request/response side.
    reg         dma_ar_valid = 1'b0;
    wire        dma_ar_ready;
    reg  [61:0] dma_ar_addr = 62'd0;
    reg  [4:0]  dma_ar_burst_words = 5'd0;
    wire        dma_r_valid;
    reg         dma_r_ready = 1'b0;
    wire [31:0] dma_r_data;
    wire        dma_r_last;
    wire        dma_r_error;

    reg         dma_aw_valid = 1'b0;
    wire        dma_aw_ready;
    reg  [61:0] dma_aw_addr = 62'd0;
    reg  [4:0]  dma_aw_burst_words = 5'd0;
    reg         dma_w_valid = 1'b0;
    wire        dma_w_ready;
    reg  [31:0] dma_w_data = 32'd0;
    reg         dma_w_last = 1'b0;
    wire        dma_b_valid;
    reg         dma_b_ready = 1'b0;
    wire        dma_b_error;

    // AWS F2 PCIM AXI4 master side (single 64-byte beats).
    wire [15:0] pcim_awid;
    wire [63:0] pcim_awaddr;
    wire [7:0]  pcim_awlen;
    wire [2:0]  pcim_awsize;
    wire [1:0]  pcim_awburst;
    wire        pcim_awvalid;
    reg         pcim_awready = 1'b0;

    wire [511:0] pcim_wdata;
    wire [63:0]  pcim_wstrb;
    wire         pcim_wlast;
    wire         pcim_wvalid;
    reg          pcim_wready = 1'b0;

    reg  [15:0]  pcim_bid = 16'd0;
    reg  [1:0]   pcim_bresp = 2'b00;
    reg          pcim_bvalid = 1'b0;
    wire         pcim_bready;

    wire [15:0]  pcim_arid;
    wire [63:0]  pcim_araddr;
    wire [7:0]   pcim_arlen;
    wire [2:0]   pcim_arsize;
    wire [1:0]   pcim_arburst;
    wire         pcim_arvalid;
    reg          pcim_arready = 1'b0;

    reg  [15:0]  pcim_rid = 16'd0;
    reg  [511:0] pcim_rdata = 512'd0;
    reg  [1:0]   pcim_rresp = 2'b00;
    reg          pcim_rlast = 1'b1;
    reg          pcim_rvalid = 1'b0;
    wire         pcim_rready;

    orcus_v2_pcim_dma_bridge dut (
        .clk(clk), .rst(rst),
        .dma_ar_valid(dma_ar_valid), .dma_ar_ready(dma_ar_ready),
        .dma_ar_addr(dma_ar_addr), .dma_ar_burst_words(dma_ar_burst_words),
        .dma_r_valid(dma_r_valid), .dma_r_ready(dma_r_ready),
        .dma_r_data(dma_r_data), .dma_r_last(dma_r_last), .dma_r_error(dma_r_error),
        .dma_aw_valid(dma_aw_valid), .dma_aw_ready(dma_aw_ready),
        .dma_aw_addr(dma_aw_addr), .dma_aw_burst_words(dma_aw_burst_words),
        .dma_w_valid(dma_w_valid), .dma_w_ready(dma_w_ready),
        .dma_w_data(dma_w_data), .dma_w_last(dma_w_last),
        .dma_b_valid(dma_b_valid), .dma_b_ready(dma_b_ready), .dma_b_error(dma_b_error),
        .m_pcim_awid(pcim_awid), .m_pcim_awaddr(pcim_awaddr),
        .m_pcim_awlen(pcim_awlen), .m_pcim_awsize(pcim_awsize),
        .m_pcim_awburst(pcim_awburst), .m_pcim_awvalid(pcim_awvalid),
        .m_pcim_awready(pcim_awready),
        .m_pcim_wdata(pcim_wdata), .m_pcim_wstrb(pcim_wstrb),
        .m_pcim_wlast(pcim_wlast), .m_pcim_wvalid(pcim_wvalid),
        .m_pcim_wready(pcim_wready),
        .m_pcim_bid(pcim_bid), .m_pcim_bresp(pcim_bresp),
        .m_pcim_bvalid(pcim_bvalid), .m_pcim_bready(pcim_bready),
        .m_pcim_arid(pcim_arid), .m_pcim_araddr(pcim_araddr),
        .m_pcim_arlen(pcim_arlen), .m_pcim_arsize(pcim_arsize),
        .m_pcim_arburst(pcim_arburst), .m_pcim_arvalid(pcim_arvalid),
        .m_pcim_arready(pcim_arready),
        .m_pcim_rid(pcim_rid), .m_pcim_rdata(pcim_rdata),
        .m_pcim_rresp(pcim_rresp), .m_pcim_rlast(pcim_rlast),
        .m_pcim_rvalid(pcim_rvalid), .m_pcim_rready(pcim_rready)
    );

    // Exercise the real DMA engine's sub-burst splitting at a 64-byte line.
    reg          e_cmd_valid = 1'b0;
    reg  [319:0] e_descriptor = 320'd0;
    wire         e_cmd_ready;
    wire         e_ar_valid;
    wire [61:0]  e_ar_addr;
    wire [4:0]   e_ar_words;

    orcus_v2_dma_engine dma_engine_boundary_probe (
        .clk(clk), .rst(rst), .cmd_valid(e_cmd_valid), .cmd_ready(e_cmd_ready),
        .descriptor(e_descriptor), .done(), .error(), .completed_units(),
        .ar_valid(e_ar_valid), .ar_ready(1'b0), .ar_addr(e_ar_addr),
        .ar_burst_words(e_ar_words), .r_valid(1'b0), .r_ready(),
        .r_data(32'd0), .r_last(1'b0), .r_error(1'b0),
        .aw_valid(), .aw_ready(1'b0), .aw_addr(), .aw_burst_words(),
        .w_valid(), .w_ready(1'b0), .w_data(), .w_last(),
        .b_valid(1'b0), .b_ready(), .b_error(1'b0),
        .wr_req(), .wr_addr(), .wr_data(), .wr_grant(8'd0),
        .rd_req(), .rd_addr(), .rd_grant(12'd0), .rd_client_data(384'd0)
    );

    integer timeout_cycles;
    integer lane;

    task send_read_address;
        input [61:0] address;
        input [4:0] words;
        begin
            @(negedge clk);
            dma_ar_addr = address;
            dma_ar_burst_words = words;
            dma_ar_valid = 1'b1;
            timeout_cycles = 0;
            while ((dma_ar_ready !== 1'b1) && (timeout_cycles < 30)) begin
                @(negedge clk);
                timeout_cycles = timeout_cycles + 1;
            end
            if (dma_ar_ready !== 1'b1)
                $fatal(1, "timeout waiting for DMA ARREADY");
            @(posedge clk);
            @(negedge clk);
            dma_ar_valid = 1'b0;
        end
    endtask

    task send_write_address;
        input [61:0] address;
        input [4:0] words;
        begin
            @(negedge clk);
            dma_aw_addr = address;
            dma_aw_burst_words = words;
            dma_aw_valid = 1'b1;
            timeout_cycles = 0;
            while ((dma_aw_ready !== 1'b1) && (timeout_cycles < 30)) begin
                @(negedge clk);
                timeout_cycles = timeout_cycles + 1;
            end
            if (dma_aw_ready !== 1'b1)
                $fatal(1, "timeout waiting for DMA AWREADY");
            @(posedge clk);
            @(negedge clk);
            dma_aw_valid = 1'b0;
        end
    endtask

    task send_write_word;
        input [31:0] data;
        input last;
        begin
            timeout_cycles = 0;
            while ((dma_w_ready !== 1'b1) && (timeout_cycles < 30)) begin
                @(negedge clk);
                timeout_cycles = timeout_cycles + 1;
            end
            if (dma_w_ready !== 1'b1)
                $fatal(1, "timeout waiting for DMA WREADY");
            dma_w_valid = 1'b1;
            dma_w_data = data;
            dma_w_last = last;
            @(posedge clk);
            @(negedge clk);
            dma_w_valid = 1'b0;
            dma_w_last = 1'b0;
        end
    endtask

    initial begin
        repeat (4) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;

        // Read two words from lanes 14 and 15 of an aligned PCIM beat.
        send_read_address(62'h38, 5'd2);
        timeout_cycles = 0;
        while ((pcim_arvalid !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_arvalid !== 1'b1) $fatal(1, "PCIM ARVALID timeout");
        if (pcim_araddr !== 64'h0 || pcim_arlen !== 8'd0 ||
            pcim_arsize !== 3'd6 || pcim_arburst !== 2'b01)
            $fatal(1, "PCIM read address/size/burst mismatch");
        if (pcim_arid !== 16'd0) $fatal(1, "unexpected PCIM ARID");

        pcim_arready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_arready = 1'b0;
        for (lane = 0; lane < 16; lane = lane + 1)
            pcim_rdata[lane*32 +: 32] = 32'hA500_0000 + lane;
        pcim_rid = 16'd0;
        pcim_rresp = 2'b00;
        pcim_rlast = 1'b1;
        pcim_rvalid = 1'b1;
        timeout_cycles = 0;
        while ((pcim_rready !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_rready !== 1'b1) $fatal(1, "PCIM RREADY timeout");
        @(posedge clk);
        @(negedge clk);
        pcim_rvalid = 1'b0;

        if (dma_r_valid !== 1'b1 || dma_r_data !== 32'hA500_000E ||
            dma_r_last !== 1'b0 || dma_r_error !== 1'b0)
            $fatal(1, "first 32-bit read lane mismatch");
        repeat (2) begin
            @(negedge clk);
            if (dma_r_valid !== 1'b1 || dma_r_data !== 32'hA500_000E)
                $fatal(1, "read payload was not held under backpressure");
        end
        dma_r_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        if (dma_r_valid !== 1'b1 || dma_r_data !== 32'hA500_000F ||
            dma_r_last !== 1'b1 || dma_r_error !== 1'b0)
            $fatal(1, "second 32-bit read lane / LAST mismatch");
        @(posedge clk);
        @(negedge clk);
        dma_r_ready = 1'b0;
        if (dma_r_valid !== 1'b0) $fatal(1, "read response did not retire");

        // A response with the wrong PCIM RID must be delivered as an error.
        send_read_address(62'h00, 5'd1);
        timeout_cycles = 0;
        while ((pcim_arvalid !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_arvalid !== 1'b1) $fatal(1, "RID-check ARVALID timeout");
        pcim_arready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_arready = 1'b0;
        pcim_rdata = 512'hBEEF;
        pcim_rid = 16'd1;
        pcim_rresp = 2'b00;
        pcim_rlast = 1'b1;
        pcim_rvalid = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_rvalid = 1'b0;
        if (dma_r_valid !== 1'b1 || dma_r_error !== 1'b1 ||
            dma_r_data !== 32'h0000_BEEF || dma_r_last !== 1'b1)
            $fatal(1, "unexpected PCIM RID was not surfaced as a DMA error");
        dma_r_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_r_ready = 1'b0;
        if (dma_r_valid !== 1'b0) $fatal(1, "RID error response did not retire");

        // A malformed multi-beat PCIM read must be drained through RLAST;
        // the captured 32-bit word is returned as an error, not deadlocked.
        send_read_address(62'h00, 5'd1);
        timeout_cycles = 0;
        while ((pcim_arvalid !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_arvalid !== 1'b1) $fatal(1, "malformed-read PCIM ARVALID timeout");
        pcim_arready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_arready = 1'b0;
        pcim_rdata = 512'h1234;
        pcim_rid = 16'd0;
        pcim_rresp = 2'b00;
        pcim_rlast = 1'b0;
        pcim_rvalid = 1'b1;
        timeout_cycles = 0;
        while ((pcim_rready !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_rready !== 1'b1) $fatal(1, "malformed-read RREADY timeout");
        @(posedge clk);
        @(negedge clk);
        pcim_rvalid = 1'b0;
        if (dma_r_valid !== 1'b0)
            $fatal(1, "DMA valid was exposed before malformed PCIM response drained");

        pcim_rdata = 512'h5678;
        pcim_rlast = 1'b1;
        pcim_rvalid = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_rvalid = 1'b0;
        if (dma_r_valid !== 1'b1 || dma_r_error !== 1'b1 ||
            dma_r_data !== 32'h0000_1234 || dma_r_last !== 1'b1)
            $fatal(1, "missing RLAST was not surfaced after response drain");
        dma_r_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_r_ready = 1'b0;
        if (dma_r_valid !== 1'b0) $fatal(1, "malformed PCIM read did not retire after RLAST");

        // Reject a 2-word request beginning at lane 15 without a PCIM access.
        send_read_address(62'h3C, 5'd2);
        if (pcim_arvalid !== 1'b0) $fatal(1, "invalid read crossed 64-byte beat");
        if (dma_r_valid !== 1'b1 || dma_r_error !== 1'b1 ||
            dma_r_last !== 1'b0)
            $fatal(1, "invalid read did not return first error word");
        dma_r_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        if (dma_r_valid !== 1'b1 || dma_r_error !== 1'b1 ||
            dma_r_last !== 1'b1)
            $fatal(1, "invalid read did not return final error word");
        @(posedge clk);
        @(negedge clk);
        dma_r_ready = 1'b0;
        if (dma_r_valid !== 1'b0) $fatal(1, "invalid read response did not retire");

        // Write two words to lanes 14 and 15; only those eight bytes strobe.
        send_write_address(62'h38, 5'd2);
        send_write_word(32'h1122_3344, 1'b0);
        send_write_word(32'h5566_7788, 1'b1);
        if (pcim_awvalid !== 1'b1 || pcim_wvalid !== 1'b1)
            $fatal(1, "PCIM write channels were not issued");
        if (pcim_awaddr !== 64'h0 || pcim_awlen !== 8'd0 ||
            pcim_awsize !== 3'd6 || pcim_awburst !== 2'b01)
            $fatal(1, "PCIM write address/size/burst mismatch");
        if (pcim_wdata[14*32 +: 32] !== 32'h1122_3344 ||
            pcim_wdata[15*32 +: 32] !== 32'h5566_7788)
            $fatal(1, "PCIM write data lane packing mismatch");
        if (pcim_wstrb !== 64'hFF00_0000_0000_0000 || pcim_wlast !== 1'b1)
            $fatal(1, "PCIM write strobes/LAST mismatch");

        pcim_awready = 1'b1;
        pcim_wready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_awready = 1'b0;
        pcim_wready = 1'b0;
        timeout_cycles = 0;
        while ((pcim_bready !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_bready !== 1'b1) $fatal(1, "PCIM BREADY timeout");
        pcim_bid = 16'd0;
        pcim_bresp = 2'b00;
        pcim_bvalid = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_bvalid = 1'b0;
        if (dma_b_valid !== 1'b1 || dma_b_error !== 1'b0)
            $fatal(1, "successful write response mismatch");
        repeat (2) begin
            @(negedge clk);
            if (dma_b_valid !== 1'b1 || dma_b_error !== 1'b0)
                $fatal(1, "write response was not held under backpressure");
        end
        dma_b_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_b_ready = 1'b0;
        if (dma_b_valid !== 1'b0) $fatal(1, "write response did not retire");

        // A nonzero PCIM BID must turn an otherwise successful B response into an error.
        send_write_address(62'h00, 5'd1);
        send_write_word(32'hCAFE_D00D, 1'b1);
        if (pcim_awvalid !== 1'b1 || pcim_wvalid !== 1'b1)
            $fatal(1, "BID-check write channels were not issued");
        pcim_awready = 1'b1;
        pcim_wready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_awready = 1'b0;
        pcim_wready = 1'b0;
        timeout_cycles = 0;
        while ((pcim_bready !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (pcim_bready !== 1'b1) $fatal(1, "BID-check BREADY timeout");
        pcim_bid = 16'd1;
        pcim_bresp = 2'b00;
        pcim_bvalid = 1'b1;
        @(posedge clk);
        @(negedge clk);
        pcim_bvalid = 1'b0;
        if (dma_b_valid !== 1'b1 || dma_b_error !== 1'b1)
            $fatal(1, "unexpected PCIM BID was not surfaced as a DMA error");
        dma_b_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_b_ready = 1'b0;
        if (dma_b_valid !== 1'b0) $fatal(1, "BID error response did not retire");

        // DMA WLAST must agree with the advertised 32-bit word count.
        send_write_address(62'h00, 5'd2);
        send_write_word(32'h0000_1111, 1'b0);
        send_write_word(32'h0000_2222, 1'b0);
        if (pcim_awvalid !== 1'b0 || pcim_wvalid !== 1'b0)
            $fatal(1, "mismatched DMA WLAST emitted a PCIM write");
        if (dma_b_valid !== 1'b1 || dma_b_error !== 1'b1)
            $fatal(1, "mismatched DMA WLAST did not return an error");
        dma_b_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_b_ready = 1'b0;
        if (dma_b_valid !== 1'b0) $fatal(1, "WLAST error response did not retire");

        // Reject a crossing write before it can issue any PCIM AW/W transaction.
        send_write_address(62'h3C, 5'd2);
        send_write_word(32'hDEAD_BEEF, 1'b0);
        send_write_word(32'hCAFE_BABE, 1'b1);
        if (pcim_awvalid !== 1'b0 || pcim_wvalid !== 1'b0)
            $fatal(1, "invalid write emitted a partial PCIM transaction");
        if (dma_b_valid !== 1'b1 || dma_b_error !== 1'b1)
            $fatal(1, "invalid write did not return a DMA error");
        dma_b_ready = 1'b1;
        @(posedge clk);
        @(negedge clk);
        dma_b_ready = 1'b0;
        if (dma_b_valid !== 1'b0) $fatal(1, "invalid write error did not retire");

        // Real DMA engine must split a request at the current 64-byte beat.
        e_descriptor = 320'd0;
        e_descriptor[7:0] = 8'h01;       // WEIGHT_LOAD
        e_descriptor[35:20] = 16'd4;     // four 32-bit words
        e_descriptor[127:126] = 2'b01;   // external IOVA
        e_descriptor[125:64] = 62'h38;   // starts at lane 14
        e_descriptor[189:128] = 64'd0;   // local Bank 0 word address
        e_cmd_valid = 1'b1;
        @(posedge clk);
        @(negedge clk);
        e_cmd_valid = 1'b0;
        timeout_cycles = 0;
        while ((e_ar_valid !== 1'b1) && (timeout_cycles < 30)) begin
            @(negedge clk);
            timeout_cycles = timeout_cycles + 1;
        end
        if (e_ar_valid !== 1'b1) $fatal(1, "DMA engine ARVALID timeout");
        if (e_ar_addr !== 62'h38 || e_ar_words !== 5'd2)
            $fatal(1, "DMA engine failed to split at 64-byte beat boundary");

        $display("PASS: ORCUS PCIM bridge read/write, backpressure, error fencing, and 64-byte split");
        $finish;
    end

    initial begin
        #20000;
        $fatal(1, "global simulation timeout");
    end
endmodule
