// ORCUS M5.1 — portable AXI4-Lite-style host control wrapper.
// One outstanding write and one outstanding read are supported. AW/W are independent.
module orcus_host_tile #(
    parameter integer LANES = 8
) (
    input wire clk, input wire reset,
    input wire [31:0] s_awaddr, input wire s_awvalid, output wire s_awready,
    input wire [31:0] s_wdata, input wire [3:0] s_wstrb, input wire s_wvalid, output wire s_wready,
    output reg [1:0] s_bresp, output reg s_bvalid, input wire s_bready,
    input wire [31:0] s_araddr, input wire s_arvalid, output wire s_arready,
    output reg [31:0] s_rdata, output reg [1:0] s_rresp, output reg s_rvalid, input wire s_rready,
    output wire irq
);
    localparam integer MEMORY_BITS=16384, WORD_WIDTH=LANES*4;
    localparam integer DEPTH=MEMORY_BITS/WORD_WIDTH;
    localparam integer ADDR_WIDTH=$clog2(DEPTH), K_WIDTH=$clog2(DEPTH+1);
    localparam integer REQUIRED_CHUNKS=(WORD_WIDTH+31)/32;
    localparam [31:0] CONTROL=32'h00, STATUS=32'h04, ERROR_CODE=32'h08,
      GEOMETRY=32'h0c, BASE_ADDR=32'h10, K_LENGTH=32'h14, COMMAND_TAG=32'h18,
      MEM_ADDR=32'h1c, MEM_SELECT=32'h20, DATA0=32'h24, DATA1=32'h28,
      DATA2=32'h2c, DATA3=32'h30, MEM_COMMIT=32'h34, RESULT_LO=32'h38,
      RESULT_HI=32'h3c, RESULT_TAG=32'h40, IRQ_STATUS=32'h44;
    localparam [7:0] ERR_WRITE_BUSY=1, ERR_INVALID_K=2, ERR_RANGE=3,
      ERR_INCOMPLETE_WORD=4, ERR_SEQUENCE=5;

    reg aw_hold, w_hold;
    reg [31:0] awaddr_hold, wdata_hold;
    reg [3:0] wstrb_hold;
    assign s_awready=!aw_hold && !s_bvalid;
    assign s_wready=!w_hold && !s_bvalid;
    assign s_arready=!s_rvalid;

    reg [31:0] base_reg, k_reg, tag_reg, mem_addr_reg;
    reg mem_select_reg, irq_enable_reg;
    reg [31:0] data0_reg, data1_reg, data2_reg, data3_reg;
    reg [3:0] staging_valid;
    reg done_sticky, error_sticky, irq_pending;
    reg [7:0] error_code_reg;
    reg [31:0] result_lo_reg, result_tag_reg;
    reg start_pulse, a_we_reg, b_we_reg;
    reg [ADDR_WIDTH-1:0] tile_wr_addr;
    reg [WORD_WIDTH-1:0] tile_a_wdata, tile_b_wdata;
    wire tile_busy, tile_done, tile_result_valid;
    wire signed [19:0] tile_result_data;
    wire [31:0] geometry_word=(LANES<<24)|(WORD_WIDTH<<16)|DEPTH;
    assign irq=irq_enable_reg && irq_pending;

    function [31:0] merge_bytes(input [31:0] oldv,input [31:0] newv,input [3:0] strb);
      integer i;
      begin
        merge_bytes=oldv;
        for(i=0;i<4;i=i+1) if(strb[i]) merge_bytes[i*8 +: 8]=newv[i*8 +: 8];
      end
    endfunction

    function [31:0] read_reg(input [31:0] addr);
      begin
        case(addr)
          CONTROL: read_reg={31'd0,irq_enable_reg};
          STATUS: read_reg={29'd0,error_sticky,done_sticky,tile_busy};
          ERROR_CODE: read_reg={24'd0,error_code_reg};
          GEOMETRY: read_reg=geometry_word;
          BASE_ADDR: read_reg=base_reg;
          K_LENGTH: read_reg=k_reg;
          COMMAND_TAG: read_reg=tag_reg;
          MEM_ADDR: read_reg=mem_addr_reg;
          MEM_SELECT: read_reg={31'd0,mem_select_reg};
          DATA0: read_reg=data0_reg;
          DATA1: read_reg=data1_reg;
          DATA2: read_reg=data2_reg;
          DATA3: read_reg=data3_reg;
          RESULT_LO: read_reg=result_lo_reg;
          RESULT_HI: read_reg=32'd0;
          RESULT_TAG: read_reg=result_tag_reg;
          IRQ_STATUS: read_reg={31'd0,irq_pending};
          default: read_reg=32'd0;
        endcase
      end
    endfunction

    orcus_inference_tile #(.LANES(LANES)) u_tile (
      .clk(clk),.reset(reset),.wr_addr(tile_wr_addr),.a_we(a_we_reg),.b_we(b_we_reg),
      .a_wdata(tile_a_wdata),.b_wdata(tile_b_wdata),.start(start_pulse),
      .base_addr(base_reg[ADDR_WIDTH-1:0]),.k_length(k_reg[K_WIDTH-1:0]),
      .busy(tile_busy),.done(tile_done),.result_valid(tile_result_valid),
      .result_data(tile_result_data)
    );

    integer j;
    reg [31:0] request_end;
    reg [WORD_WIDTH-1:0] packed_word;
    always @(posedge clk) begin
      if(reset) begin
        aw_hold<=0; w_hold<=0; awaddr_hold<=0; wdata_hold<=0; wstrb_hold<=0;
        s_bresp<=0; s_bvalid<=0; s_rdata<=0; s_rresp<=0; s_rvalid<=0;
        base_reg<=0; k_reg<=0; tag_reg<=0; mem_addr_reg<=0; mem_select_reg<=0;
        irq_enable_reg<=0; data0_reg<=0; data1_reg<=0; data2_reg<=0; data3_reg<=0;
        staging_valid<=0; done_sticky<=0; error_sticky<=0; irq_pending<=0;
        error_code_reg<=0; result_lo_reg<=0; result_tag_reg<=0;
        start_pulse<=0; a_we_reg<=0; b_we_reg<=0; tile_wr_addr<=0;
        tile_a_wdata<=0; tile_b_wdata<=0;
      end else begin
        start_pulse<=0; a_we_reg<=0; b_we_reg<=0;
        if(s_awvalid && s_awready) begin awaddr_hold<=s_awaddr; aw_hold<=1; end
        if(s_wvalid && s_wready) begin wdata_hold<=s_wdata; wstrb_hold<=s_wstrb; w_hold<=1; end
        if(s_bvalid && s_bready) s_bvalid<=0;
        if(aw_hold && w_hold && !s_bvalid) begin
          aw_hold<=0; w_hold<=0; s_bvalid<=1; s_bresp<=0;
          if(wstrb_hold==0) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
          else if(tile_busy && awaddr_hold!=STATUS && awaddr_hold!=IRQ_STATUS && awaddr_hold!=CONTROL) begin
            error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_WRITE_BUSY;
          end else case(awaddr_hold)
            CONTROL: if(wstrb_hold[0]) begin
              irq_enable_reg<=wdata_hold[1];
              if(wdata_hold[0]) begin
                if(tile_busy) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_WRITE_BUSY; end
                else if(k_reg==0 || k_reg>DEPTH) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_INVALID_K; end
                else begin
                  request_end=base_reg+k_reg;
                  if(base_reg>=DEPTH || request_end>DEPTH) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_RANGE; end
                  else start_pulse<=1;
                end
              end
            end
            STATUS: if(wstrb_hold[0]) begin
              if(wdata_hold[1]) done_sticky<=0;
              if(wdata_hold[2]) begin error_sticky<=0; error_code_reg<=0; end
            end
            BASE_ADDR: base_reg<=merge_bytes(base_reg,wdata_hold,wstrb_hold);
            K_LENGTH: k_reg<=merge_bytes(k_reg,wdata_hold,wstrb_hold);
            COMMAND_TAG: tag_reg<=merge_bytes(tag_reg,wdata_hold,wstrb_hold);
            MEM_ADDR: mem_addr_reg<=merge_bytes(mem_addr_reg,wdata_hold,wstrb_hold);
            MEM_SELECT: if(wstrb_hold[0]) mem_select_reg<=wdata_hold[0];
            DATA0: begin
              if(wstrb_hold!=4'hf) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
              else begin data0_reg<=merge_bytes(data0_reg,wdata_hold,wstrb_hold); staging_valid[0]<=1; end
            end
            DATA1: begin
              if(wstrb_hold!=4'hf) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
              else begin data1_reg<=merge_bytes(data1_reg,wdata_hold,wstrb_hold); staging_valid[1]<=1; end
            end
            DATA2: begin
              if(wstrb_hold!=4'hf) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
              else begin data2_reg<=merge_bytes(data2_reg,wdata_hold,wstrb_hold); staging_valid[2]<=1; end
            end
            DATA3: begin
              if(wstrb_hold!=4'hf) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
              else begin data3_reg<=merge_bytes(data3_reg,wdata_hold,wstrb_hold); staging_valid[3]<=1; end
            end
            MEM_COMMIT: if(wdata_hold[0]) begin
              if(tile_busy) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_WRITE_BUSY; end
              else if(mem_addr_reg>=DEPTH) begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_RANGE; end
              else if(staging_valid[REQUIRED_CHUNKS-1:0] != {REQUIRED_CHUNKS{1'b1}}) begin
                error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_INCOMPLETE_WORD;
              end else if(LANES==4 && data0_reg[31:16]!=0) begin
                error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE;
              end else begin
                packed_word={data3_reg,data2_reg,data1_reg,data0_reg};
                tile_wr_addr<=mem_addr_reg[ADDR_WIDTH-1:0];
                if(mem_select_reg) begin tile_b_wdata<=packed_word; b_we_reg<=1; end
                else begin tile_a_wdata<=packed_word; a_we_reg<=1; end
                staging_valid<=0;
              end
            end
            IRQ_STATUS: if(wstrb_hold[0] && wdata_hold[0]) irq_pending<=0;
            default: begin error_sticky<=1; if(!error_sticky) error_code_reg<=ERR_SEQUENCE; end
          endcase
        end
        if(s_arvalid && s_arready) begin s_rdata<=read_reg(s_araddr); s_rresp<=0; s_rvalid<=1; end
        if(s_rvalid && s_rready) s_rvalid<=0;
        if(tile_done) begin
          done_sticky<=1; irq_pending<=1;
          result_lo_reg<={{12{tile_result_data[19]}},tile_result_data};
          result_tag_reg<=tag_reg;
        end
      end
    end
endmodule
