// ORCUS M5.3 — parameterized multi-tile inference fabric.
// Supports 1, 2, 4, or 16 independent 8-lane tiles behind one host register bus.
// Each tile owns its A/B scratchpads and compute pipeline. A writes are one-hot;
// B writes may broadcast to any nonempty tile mask. Result slots are reserved
// before dispatch so completion bursts cannot overflow the host result FIFO.
module orcus_tile_array #(
    parameter integer LANES = 8,
    parameter integer TILE_COUNT = 4,
    parameter integer FIFO_DEPTH = 64,
    parameter integer ARBITRATION_MODE = 0, // 0=centralized, 1=4-tile grouped collector
    parameter integer GROUP_SIZE = 4,
    parameter integer REGISTER_BUSY_SNAPSHOT = 0,
    // Opt-in two-stage, four-tile-local MEM_COMMIT distribution. Default 0
    // preserves the original M5.2 host-write timing and behavior.
    parameter integer REGISTER_TILE_WRITE_FANOUT = 0
) (
    input wire clk, input wire reset,
    input wire [31:0] s_awaddr, input wire s_awvalid, output wire s_awready,
    input wire [31:0] s_wdata, input wire [3:0] s_wstrb, input wire s_wvalid, output wire s_wready,
    output reg [1:0] s_bresp, output reg s_bvalid, input wire s_bready,
    input wire [31:0] s_araddr, input wire s_arvalid, output wire s_arready,
    output reg [31:0] s_rdata, output reg [1:0] s_rresp, output reg s_rvalid, input wire s_rready,
    output wire irq
);
    localparam integer MEMORY_BITS = 16384;
    localparam integer WORD_WIDTH = LANES * 4;
    localparam integer DEPTH = MEMORY_BITS / WORD_WIDTH;
    localparam [($clog2(DEPTH)+1)-1:0] DEPTH_EXT = DEPTH;
    localparam [$clog2(DEPTH+1)-1:0] DEPTH_K = DEPTH;
    localparam integer ADDR_WIDTH = $clog2(DEPTH);
    localparam integer K_WIDTH = $clog2(DEPTH + 1);
    localparam integer TILE_ID_WIDTH = (TILE_COUNT <= 1) ? 1 : $clog2(TILE_COUNT);
    localparam integer TILE_COUNT_WIDTH = $clog2(TILE_COUNT + 1);
    localparam integer PTR_WIDTH = $clog2(FIFO_DEPTH);
    localparam integer COUNT_WIDTH = $clog2(FIFO_DEPTH + 1);
    localparam integer FIFO_WORD_WIDTH = TILE_ID_WIDTH + 16 + 20;
    localparam integer GROUP_COUNT = (TILE_COUNT + GROUP_SIZE - 1) / GROUP_SIZE;

    localparam [31:0] CONTROL=32'h00, STATUS=32'h04, ERROR_CODE=32'h08,
      TILE_MASK=32'h0c, COMMAND_TAG=32'h10, BASE_ADDR=32'h14, K_LENGTH=32'h18,
      MEM_ADDR=32'h1c, MEM_SELECT=32'h20, DATA=32'h24, MEM_COMMIT=32'h28,
      RESULT_STATUS=32'h2c, RESULT_DATA=32'h30, RESULT_META=32'h34,
      RESULT_POP=32'h38, BUSY_MASK=32'h3c, DONE_MASK=32'h40, FIFO_RESERVED=32'h44,
      TILE_ERROR_MASK=32'h48;

    localparam [7:0] ERR_BUSY=1, ERR_INVALID_K=2, ERR_RANGE=3,
      ERR_EMPTY_MASK=4, ERR_FIFO_CAPACITY=5, ERR_A_MASK_NOT_ONEHOT=6, ERR_MEM_ADDRESS=7;

    reg aw_hold, w_hold;
    reg [31:0] awaddr_hold, wdata_hold;
    reg [3:0] wstrb_hold;
    reg write_response_pending, write_commit_pending;
    reg [TILE_COUNT-1:0] write_commit_mask_q;
    reg [ADDR_WIDTH-1:0] write_commit_addr_q;
    reg [WORD_WIDTH-1:0] write_commit_data_q;
    reg write_commit_select_q;
    reg [GROUP_COUNT-1:0] group_write_pending;
    reg [GROUP_SIZE-1:0] group_write_mask [0:GROUP_COUNT-1];
    reg [ADDR_WIDTH-1:0] group_write_addr [0:GROUP_COUNT-1];
    reg [WORD_WIDTH-1:0] group_write_data [0:GROUP_COUNT-1];
    reg group_write_select [0:GROUP_COUNT-1];
    assign s_awready = !aw_hold && !s_bvalid && !write_response_pending;
    assign s_wready = !w_hold && !s_bvalid && !write_response_pending;
    assign s_arready = !s_rvalid;

    reg [TILE_COUNT-1:0] tile_mask_reg;
    // Registered TILE_MASK properties keep mask decode off the MEM_COMMIT -> BVALID path.
    reg tile_mask_nonzero, tile_mask_onehot;
    reg [15:0] command_tag_reg;
    reg [31:0] base_reg, k_reg, mem_addr_reg, data_reg;
    // Dispatch bounds are updated with BASE_ADDR/K_LENGTH writes, keeping
    // the base+K carry chain out of the dispatch/start timing cone.
    reg base_addr_valid_q, k_length_valid_q, dispatch_range_valid_q;
    reg [ADDR_WIDTH:0] dispatch_end_q;
    reg [31:0] dispatch_base_candidate, dispatch_k_candidate;
    reg mem_select_reg, irq_enable_reg;
    reg [7:0] error_code_reg;
    reg error_sticky;
    reg [TILE_COUNT-1:0] done_sticky, tile_error_sticky;

    reg [TILE_COUNT-1:0] tile_start, tile_a_we, tile_b_we;
    reg [ADDR_WIDTH-1:0] tile_wr_addr [0:TILE_COUNT-1];
    reg [WORD_WIDTH-1:0] tile_a_wdata [0:TILE_COUNT-1];
    reg [WORD_WIDTH-1:0] tile_b_wdata [0:TILE_COUNT-1];
    reg [15:0] tile_tag [0:TILE_COUNT-1];
    wire [TILE_COUNT-1:0] tile_busy, tile_done, tile_result_valid;
    wire [TILE_COUNT*20-1:0] tile_result_data;

    reg [FIFO_WORD_WIDTH-1:0] result_fifo [0:FIFO_DEPTH-1];
    reg [PTR_WIDTH-1:0] fifo_wr_ptr, fifo_rd_ptr;
    reg [COUNT_WIDTH-1:0] fifo_count, reserved_slots, free_slots;
    reg [TILE_COUNT-1:0] pending_valid;
    reg [19:0] pending_result_data [0:TILE_COUNT-1];
    reg [15:0] pending_result_tag [0:TILE_COUNT-1];
    reg collector_valid;
    reg [FIFO_WORD_WIDTH-1:0] collector_word;
    reg [TILE_ID_WIDTH-1:0] collector_select;
    reg collector_found;

    wire [TILE_COUNT-1:0] effective_busy = tile_busy | tile_start | pending_valid | tile_result_valid;
    // Optional per-tile busy snapshot cuts the cross-tile result-valid to
    // host-write/dispatch feedback path. Default remains combinational for
    // legacy callers; M5.3's 16-tile physical configurations opt in.
    reg [TILE_COUNT-1:0] effective_busy_q;
    wire [TILE_COUNT-1:0] dispatch_busy_mask =
        (REGISTER_BUSY_SNAPSHOT != 0) ? effective_busy_q : effective_busy;
    wire selected_busy = |(dispatch_busy_mask & tile_mask_reg);
    reg [TILE_COUNT_WIDTH-1:0] selected_count;
    reg [TILE_COUNT_WIDTH-1:0] push_count;
    integer ci;
    integer group_count_tmp, group_index_tmp, lane_index_tmp, tile_index_tmp;
    always @* begin
        push_count = collector_valid ? 1 : 0;
        collector_found = 0;
        collector_select = 0;
        if (ARBITRATION_MODE==0) begin
            for (ci=0; ci<TILE_COUNT; ci=ci+1)
                if (pending_valid[ci] && !collector_found) begin
                    collector_found = 1;
                    collector_select = ci;
                end
        end else begin
            for (group_index_tmp=0; group_index_tmp<GROUP_COUNT; group_index_tmp=group_index_tmp+1) begin
                for (lane_index_tmp=0; lane_index_tmp<GROUP_SIZE; lane_index_tmp=lane_index_tmp+1) begin
                    tile_index_tmp=group_index_tmp*GROUP_SIZE+lane_index_tmp;
                    if (tile_index_tmp<TILE_COUNT && pending_valid[tile_index_tmp] && !collector_found) begin
                        collector_found = 1;
                        collector_select = tile_index_tmp;
                    end
                end
            end
        end
    end

    wire bus_write_fire = aw_hold && w_hold && !s_bvalid;
    wire dispatch_request = bus_write_fire && (awaddr_hold==CONTROL) &&
                            wstrb_hold[0] && wdata_hold[0];
    // Narrow, explicitly bounded host-address arithmetic. The 32-bit AXI
    // registers are checked for high bits before using the local 9/10-bit
    // address and K fields, avoiding replicated wide adders in every tile.
    // Registered bounds properties are refreshed atomically with each accepted
    // BASE_ADDR or K_LENGTH write. dispatch_end_q is retained for the existing
    // range error check; the carry chain now terminates at these property FFs.

    wire dispatch_accept = dispatch_request && (tile_mask_reg!=0) &&
        !(|(dispatch_busy_mask & tile_mask_reg)) && dispatch_range_valid_q &&
        (selected_count<=free_slots);
    wire pop_request = bus_write_fire && (awaddr_hold==RESULT_POP) &&
                       wstrb_hold[0] && wdata_hold[0];
    wire pop_fire = pop_request && (fifo_count!=0);
    // Only valid writes are deferred. Error responses and ordinary register
    // writes retain their original single-cycle response behavior.
    wire mem_commit_defer = (REGISTER_TILE_WRITE_FANOUT != 0) &&
        (awaddr_hold==MEM_COMMIT) && (wstrb_hold!=0) && wdata_hold[0] &&
        tile_mask_nonzero && !selected_busy && (mem_addr_reg<DEPTH) &&
        (mem_select_reg || tile_mask_onehot);

    function [2:0] popcount4(input [3:0] value);
        begin
            case (value)
                4'h0: popcount4=0;
                4'h1,4'h2,4'h4,4'h8: popcount4=1;
                4'h3,4'h5,4'h6,4'h9,4'ha,4'hc: popcount4=2;
                4'h7,4'hb,4'hd,4'he: popcount4=3;
                4'hf: popcount4=4;
                default: popcount4=0;
            endcase
        end
    endfunction

    // Count the four nibbles independently, then combine them as a balanced tree.
    // The registered result removes the 16-bit serial population-count chain from
    // the dispatch-to-tile-start critical path observed in the M5.3 ECP5 report.
    function [4:0] popcount_mask(input [TILE_COUNT-1:0] mask);
        reg [15:0] padded_mask;
        reg [2:0] count0, count1, count2, count3;
        begin
            padded_mask=16'd0;
            padded_mask[TILE_COUNT-1:0]=mask;
            count0=popcount4(padded_mask[3:0]);
            count1=popcount4(padded_mask[7:4]);
            count2=popcount4(padded_mask[11:8]);
            count3=popcount4(padded_mask[15:12]);
            popcount_mask=({2'b00,count0}+{2'b00,count1})+
                          ({2'b00,count2}+{2'b00,count3});
        end
    endfunction

    function [31:0] merge_bytes(input [31:0] oldv,input [31:0] newv,input [3:0] strb);
        integer n;
        begin
            merge_bytes=oldv;
            for(n=0;n<4;n=n+1)
                if(strb[n]) merge_bytes[n*8 +: 8]=newv[n*8 +: 8];
        end
    endfunction

    function [31:0] read_reg(input [31:0] addr);
        begin
            case(addr)
                CONTROL: read_reg={30'd0,irq_enable_reg,1'b0};
                STATUS: read_reg={28'd0,error_sticky,(fifo_count!=0),(|done_sticky),(|tile_busy)};
                ERROR_CODE: read_reg={24'd0,error_code_reg};
                TILE_MASK: read_reg={{(32-TILE_COUNT){1'b0}},tile_mask_reg};
                COMMAND_TAG: read_reg={16'd0,command_tag_reg};
                BASE_ADDR: read_reg=base_reg;
                K_LENGTH: read_reg=k_reg;
                MEM_ADDR: read_reg=mem_addr_reg;
                MEM_SELECT: read_reg={31'd0,mem_select_reg};
                DATA: read_reg=data_reg;
                MEM_COMMIT: read_reg=0;
                RESULT_STATUS: read_reg={{(32-COUNT_WIDTH){1'b0}},fifo_count};
                RESULT_DATA: read_reg=(fifo_count!=0) ?
                    {{12{result_fifo[fifo_rd_ptr][19]}},result_fifo[fifo_rd_ptr][19:0]} : 32'd0;
                RESULT_META: read_reg=(fifo_count!=0) ?
                    {{(32-TILE_ID_WIDTH-16){1'b0}},
                     result_fifo[fifo_rd_ptr][FIFO_WORD_WIDTH-1 -: TILE_ID_WIDTH],
                     result_fifo[fifo_rd_ptr][35:20]} : 32'd0;
                RESULT_POP: read_reg=0;
                BUSY_MASK: read_reg={{(32-TILE_COUNT){1'b0}},tile_busy};
                DONE_MASK: read_reg={{(32-TILE_COUNT){1'b0}},done_sticky};
                TILE_ERROR_MASK: read_reg={{(32-TILE_COUNT){1'b0}},tile_error_sticky};
                FIFO_RESERVED: read_reg={{(32-COUNT_WIDTH){1'b0}},reserved_slots};
                default: read_reg=0;
            endcase
        end
    endfunction

    genvar g;
    generate for(g=0; g<TILE_COUNT; g=g+1) begin: g_tiles
        orcus_inference_tile #(.LANES(LANES), .ENABLE_EXTRA_OPERAND_PIPELINE(1), .PARENT_VALIDATES_BOUNDS(1)) u_tile (
            .clk(clk), .reset(reset), .wr_addr(tile_wr_addr[g]),
            .a_we(tile_a_we[g]), .b_we(tile_b_we[g]),
            .a_wdata(tile_a_wdata[g]), .b_wdata(tile_b_wdata[g]),
            .start(tile_start[g]), .base_addr(base_reg[ADDR_WIDTH-1:0]),
            .k_length(k_reg[K_WIDTH-1:0]), .busy(tile_busy[g]), .done(tile_done[g]),
            .result_valid(tile_result_valid[g]),
            .result_data(tile_result_data[g*20 +: 20])
        );
    end endgenerate

    assign irq = irq_enable_reg && (fifo_count!=0);

    integer i, push_offset, write_index, group_i, lane_i, grouped_tile_i;
    reg [WORD_WIDTH-1:0] packed_word;
    always @(posedge clk) begin
        if(reset) begin
            aw_hold<=0; w_hold<=0; awaddr_hold<=0; wdata_hold<=0; wstrb_hold<=0;
            s_bresp<=0; s_bvalid<=0; s_rdata<=0; s_rresp<=0; s_rvalid<=0;
            tile_mask_reg<=0; tile_mask_nonzero<=0; tile_mask_onehot<=0;
            selected_count<=0; command_tag_reg<=0; base_reg<=0; k_reg<=0;
            base_addr_valid_q<=1'b1; k_length_valid_q<=1'b0;
            dispatch_end_q<=0; dispatch_range_valid_q<=1'b0;
            dispatch_base_candidate<=0; dispatch_k_candidate<=0;
            mem_addr_reg<=0; data_reg<=0; mem_select_reg<=0; irq_enable_reg<=0;
            error_code_reg<=0; error_sticky<=0; done_sticky<=0; tile_error_sticky<=0;
            tile_start<=0; tile_a_we<=0; tile_b_we<=0;
            fifo_wr_ptr<=0; fifo_rd_ptr<=0; fifo_count<=0; reserved_slots<=0; free_slots<=FIFO_DEPTH;
            pending_valid<=0; collector_valid<=0; collector_word<=0; effective_busy_q<=0;
            write_response_pending<=0; write_commit_pending<=0; write_commit_mask_q<=0;
            write_commit_addr_q<=0; write_commit_data_q<=0; write_commit_select_q<=0;
            group_write_pending<=0;
            for(group_i=0;group_i<GROUP_COUNT;group_i=group_i+1) begin
                group_write_mask[group_i]<=0; group_write_addr[group_i]<=0;
                group_write_data[group_i]<=0; group_write_select[group_i]<=0;
            end
            for(i=0;i<TILE_COUNT;i=i+1) begin pending_result_data[i]<=0; pending_result_tag[i]<=0; end
            for(i=0;i<TILE_COUNT;i=i+1) begin
                tile_wr_addr[i]<=0; tile_a_wdata[i]<=0; tile_b_wdata[i]<=0; tile_tag[i]<=0;
            end
        end else begin
            // One register per tile: preserve locality and avoid a global
            // busy reduction on the result-valid -> host control path.
            effective_busy_q <= effective_busy;
            tile_start<=0; tile_a_we<=0; tile_b_we<=0;

            // Stage 2: replicate the captured command into four local groups.
            // Each group register drives at most GROUP_SIZE tile write ports.
            if (write_commit_pending) begin
                for(group_i=0;group_i<GROUP_COUNT;group_i=group_i+1) begin
                    group_write_mask[group_i] <= write_commit_mask_q >> (group_i*GROUP_SIZE);
                    group_write_pending[group_i] <= |((write_commit_mask_q >> (group_i*GROUP_SIZE)) & ((1 << GROUP_SIZE)-1));
                    group_write_addr[group_i] <= write_commit_addr_q;
                    group_write_data[group_i] <= write_commit_data_q;
                    group_write_select[group_i] <= write_commit_select_q;
                end
                write_commit_pending <= 0;
            end

            // Stage 3: issue tile-local write pulses from the group registers.
            // The host response is released only after these enables are raised;
            // the scratchpads consume the pulse on the following active edge.
            if (|group_write_pending) begin
                for(group_i=0;group_i<GROUP_COUNT;group_i=group_i+1) begin
                    if(group_write_pending[group_i]) begin
                        for(lane_i=0;lane_i<GROUP_SIZE;lane_i=lane_i+1) begin
                            grouped_tile_i=group_i*GROUP_SIZE+lane_i;
                            if(grouped_tile_i<TILE_COUNT && group_write_mask[group_i][lane_i]) begin
                                tile_wr_addr[grouped_tile_i] <= group_write_addr[group_i];
                                if(group_write_select[group_i]) begin
                                    tile_b_wdata[grouped_tile_i] <= group_write_data[group_i];
                                    tile_b_we[grouped_tile_i] <= 1'b1;
                                end else begin
                                    tile_a_wdata[grouped_tile_i] <= group_write_data[group_i];
                                    tile_a_we[grouped_tile_i] <= 1'b1;
                                end
                            end
                        end
                        group_write_pending[group_i] <= 0;
                    end
                end
                write_response_pending <= 0;
                s_bvalid <= 1;
            end
            if(s_awvalid && s_awready) begin awaddr_hold<=s_awaddr; aw_hold<=1; end
            if(s_wvalid && s_wready) begin wdata_hold<=s_wdata; wstrb_hold<=s_wstrb; w_hold<=1; end
            if(s_bvalid && s_bready) s_bvalid<=0;

            if(bus_write_fire) begin
                aw_hold<=0; w_hold<=0; s_bvalid<=!mem_commit_defer; s_bresp<=0;
                if(mem_commit_defer) write_response_pending<=1;
                if(wstrb_hold==0) begin
                    error_sticky<=1;
                    if(!error_sticky) error_code_reg<=ERR_EMPTY_MASK;
                end else case(awaddr_hold)
                    CONTROL: if(wstrb_hold[0]) begin
                        irq_enable_reg<=wdata_hold[1];
                        if(wdata_hold[0]) begin
                            if(tile_mask_reg==0) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_EMPTY_MASK; end
                            else if(selected_busy) begin error_sticky<=1; tile_error_sticky<=tile_error_sticky | (dispatch_busy_mask & tile_mask_reg); if(!error_sticky) error_code_reg<=ERR_BUSY; end
                            else if(!k_length_valid_q) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_INVALID_K; end
                            else if(!base_addr_valid_q || (dispatch_end_q>DEPTH_EXT)) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_RANGE; end
                            else if(selected_count>free_slots) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_FIFO_CAPACITY; end
                            else begin
                                tile_start<=tile_mask_reg;
                                for(i=0;i<TILE_COUNT;i=i+1)
                                    if(tile_mask_reg[i]) tile_tag[i]<=command_tag_reg;
                            end
                        end
                    end
                    STATUS: if(wstrb_hold[0]) begin
                        if(wdata_hold[2]) begin error_sticky<=0; error_code_reg<=0; tile_error_sticky<=0; end
                        done_sticky<=done_sticky & ~wdata_hold[TILE_COUNT-1:0];
                    end
                    TILE_MASK: if(wstrb_hold[0]) begin
                        tile_mask_reg<=wdata_hold[TILE_COUNT-1:0];
                        tile_mask_nonzero<=|wdata_hold[TILE_COUNT-1:0];
                        tile_mask_onehot<=(wdata_hold[TILE_COUNT-1:0]!={TILE_COUNT{1'b0}}) &&
                            ((wdata_hold[TILE_COUNT-1:0] & (wdata_hold[TILE_COUNT-1:0]-1'b1))=={TILE_COUNT{1'b0}});
                        selected_count<=popcount_mask(wdata_hold[TILE_COUNT-1:0]);
                    end
                    COMMAND_TAG: begin
                        if(wstrb_hold[0]) command_tag_reg[7:0]<=wdata_hold[7:0];
                        if(wstrb_hold[1]) command_tag_reg[15:8]<=wdata_hold[15:8];
                    end
                    BASE_ADDR: begin
                        dispatch_base_candidate=merge_bytes(base_reg,wdata_hold,wstrb_hold);
                        dispatch_k_candidate=k_reg;
                        base_reg<=dispatch_base_candidate;
                        base_addr_valid_q<=(dispatch_base_candidate[31:ADDR_WIDTH]==0);
                        k_length_valid_q<=(dispatch_k_candidate[31:K_WIDTH]==0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]!=0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]<=DEPTH_K);
                        dispatch_end_q<={1'b0,dispatch_base_candidate[ADDR_WIDTH-1:0]} +
                            {{(ADDR_WIDTH+1-K_WIDTH){1'b0}},dispatch_k_candidate[K_WIDTH-1:0]};
                        dispatch_range_valid_q<=(dispatch_base_candidate[31:ADDR_WIDTH]==0) &&
                            (dispatch_k_candidate[31:K_WIDTH]==0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]!=0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]<=DEPTH_K) &&
                            (({1'b0,dispatch_base_candidate[ADDR_WIDTH-1:0]} +
                              {{(ADDR_WIDTH+1-K_WIDTH){1'b0}},dispatch_k_candidate[K_WIDTH-1:0]})<=DEPTH_EXT);
                    end
                    K_LENGTH: begin
                        dispatch_base_candidate=base_reg;
                        dispatch_k_candidate=merge_bytes(k_reg,wdata_hold,wstrb_hold);
                        k_reg<=dispatch_k_candidate;
                        base_addr_valid_q<=(dispatch_base_candidate[31:ADDR_WIDTH]==0);
                        k_length_valid_q<=(dispatch_k_candidate[31:K_WIDTH]==0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]!=0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]<=DEPTH_K);
                        dispatch_end_q<={1'b0,dispatch_base_candidate[ADDR_WIDTH-1:0]} +
                            {{(ADDR_WIDTH+1-K_WIDTH){1'b0}},dispatch_k_candidate[K_WIDTH-1:0]};
                        dispatch_range_valid_q<=(dispatch_base_candidate[31:ADDR_WIDTH]==0) &&
                            (dispatch_k_candidate[31:K_WIDTH]==0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]!=0) &&
                            (dispatch_k_candidate[K_WIDTH-1:0]<=DEPTH_K) &&
                            (({1'b0,dispatch_base_candidate[ADDR_WIDTH-1:0]} +
                              {{(ADDR_WIDTH+1-K_WIDTH){1'b0}},dispatch_k_candidate[K_WIDTH-1:0]})<=DEPTH_EXT);
                    end
                    MEM_ADDR: mem_addr_reg<=merge_bytes(mem_addr_reg,wdata_hold,wstrb_hold);
                    MEM_SELECT: if(wstrb_hold[0]) mem_select_reg<=wdata_hold[0];
                    DATA: data_reg<=merge_bytes(data_reg,wdata_hold,wstrb_hold);
                    MEM_COMMIT: if(wdata_hold[0]) begin
                        if(tile_mask_reg==0) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_EMPTY_MASK; end
                        else if(selected_busy) begin error_sticky<=1; tile_error_sticky<=tile_error_sticky | (effective_busy & tile_mask_reg); if(!error_sticky) error_code_reg<=ERR_BUSY; end
                        else if(mem_addr_reg>=DEPTH) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_MEM_ADDRESS; end
                        else if(!mem_select_reg && ((tile_mask_reg & (tile_mask_reg-1'b1))!=0)) begin
                            error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_A_MASK_NOT_ONEHOT;
                        end else if (REGISTER_TILE_WRITE_FANOUT != 0) begin
                            write_commit_mask_q <= tile_mask_reg;
                            write_commit_addr_q <= mem_addr_reg[ADDR_WIDTH-1:0];
                            write_commit_data_q <= data_reg[WORD_WIDTH-1:0];
                            write_commit_select_q <= mem_select_reg;
                            write_commit_pending <= 1;
                        end else begin
                            packed_word=data_reg[WORD_WIDTH-1:0];
                            for(i=0;i<TILE_COUNT;i=i+1) if(tile_mask_reg[i]) begin
                                tile_wr_addr[i]<=mem_addr_reg[ADDR_WIDTH-1:0];
                                if(mem_select_reg) begin tile_b_wdata[i]<=packed_word; tile_b_we[i]<=1; end
                                else begin tile_a_wdata[i]<=packed_word; tile_a_we[i]<=1; end
                            end
                        end
                    end
                    RESULT_POP: begin end
                    default: begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_EMPTY_MASK; end
                endcase
            end

            if(s_arvalid && s_arready) begin s_rdata<=read_reg(s_araddr); s_rresp<=0; s_rvalid<=1; end
            if(s_rvalid && s_rready) s_rvalid<=0;

            // Local result holding isolates tile completion from the shared FIFO.
            for(i=0;i<TILE_COUNT;i=i+1) begin
                if(tile_result_valid[i]) begin
                    pending_result_data[i] <= tile_result_data[i*20 +: 20];
                    pending_result_tag[i] <= tile_tag[i];
                end
                if(collector_found && collector_select==i)
                    pending_valid[i] <= tile_result_valid[i];
                else if(tile_result_valid[i])
                    pending_valid[i] <= 1'b1;
            end
            if(collector_found) begin
                collector_word <= {collector_select, pending_result_tag[collector_select], pending_result_data[collector_select]};
                collector_valid <= 1'b1;
            end else begin
                collector_valid <= 1'b0;
            end
            if(collector_valid) begin
                result_fifo[fifo_wr_ptr] <= collector_word;
                done_sticky[collector_word[FIFO_WORD_WIDTH-1 -: TILE_ID_WIDTH]] <= 1'b1;
            end
            if(push_count!=0) fifo_wr_ptr<=fifo_wr_ptr+push_count;
            if(pop_fire) fifo_rd_ptr<=fifo_rd_ptr+1'b1;
            case({(push_count!=0),pop_fire})
                2'b10: fifo_count<=fifo_count+push_count;
                2'b01: fifo_count<=fifo_count-1'b1;
                2'b11: fifo_count<=fifo_count+push_count-1'b1;
                default: fifo_count<=fifo_count;
            endcase
            if(dispatch_accept) reserved_slots<=reserved_slots+selected_count-push_count;
            else if(push_count!=0) reserved_slots<=reserved_slots-push_count;
            case ({dispatch_accept,pop_fire})
                2'b10: free_slots <= free_slots - selected_count;
                2'b01: free_slots <= free_slots + 1'b1;
                2'b11: free_slots <= free_slots + 1'b1 - selected_count;
                default: free_slots <= free_slots;
            endcase
        end
    end

`ifndef SYNTHESIS
    initial begin
        if (!(LANES==8)) $fatal(1,"M5.3 tile fabric currently requires 8 lanes per tile");
        if (!(ARBITRATION_MODE==0 || ARBITRATION_MODE==1)) $fatal(1,"ARBITRATION_MODE must be 0 or 1");
        if (GROUP_SIZE<1) $fatal(1,"GROUP_SIZE must be positive");
        if (!(TILE_COUNT==1 || TILE_COUNT==2 || TILE_COUNT==4 || TILE_COUNT==16))
            $fatal(1,"M5.3 TILE_COUNT must be 1, 2, 4, or 16");
        if (FIFO_DEPTH<TILE_COUNT || (FIFO_DEPTH & (FIFO_DEPTH-1))!=0)
            $fatal(1,"FIFO_DEPTH must be a power of two and at least TILE_COUNT");
        if (FIFO_DEPTH>(1<<PTR_WIDTH))
            $fatal(1,"FIFO pointer width cannot represent FIFO_DEPTH");
    end
`endif
endmodule
