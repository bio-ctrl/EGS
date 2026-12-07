// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// Generic AXI4-Lite control + AXI4 DMA wrapper around orcus_v2_top.
// NOT an AWS AFI-ready top. Bind only through a separately reviewed adapter
// compiled against the exact pinned AWS FPGA HDK release and its real headers.
// No AWS shell ports, DDR signals, clocks, resets or SDE internals are guessed.
module orcus_v2_cloud_shell_wrapper #(
  parameter integer C_S_AXI_ADDR_WIDTH=12,
  parameter integer C_M_AXI_ADDR_WIDTH=64,
  parameter integer C_M_AXI_ID_WIDTH=6,
  parameter integer C_M_AXI_DATA_WIDTH=32
)(
  input wire s_axi_aclk,input wire s_axi_aresetn,
  input wire [C_S_AXI_ADDR_WIDTH-1:0] s_axi_awaddr,input wire s_axi_awvalid,output reg s_axi_awready,
  input wire [31:0] s_axi_wdata,input wire [3:0] s_axi_wstrb,input wire s_axi_wvalid,output reg s_axi_wready,
  output reg [1:0] s_axi_bresp,output reg s_axi_bvalid,input wire s_axi_bready,
  input wire [C_S_AXI_ADDR_WIDTH-1:0] s_axi_araddr,input wire s_axi_arvalid,output reg s_axi_arready,
  output reg [31:0] s_axi_rdata,output reg [1:0] s_axi_rresp,output reg s_axi_rvalid,input wire s_axi_rready,
  output wire [C_M_AXI_ID_WIDTH-1:0] m_axi_awid,output wire [C_M_AXI_ADDR_WIDTH-1:0] m_axi_awaddr,
  output wire [7:0] m_axi_awlen,output wire [2:0] m_axi_awsize,output wire [1:0] m_axi_awburst,
  output wire m_axi_awvalid,input wire m_axi_awready,
  output wire [C_M_AXI_DATA_WIDTH-1:0] m_axi_wdata,output wire [C_M_AXI_DATA_WIDTH/8-1:0] m_axi_wstrb,
  output wire m_axi_wlast,output wire m_axi_wvalid,input wire m_axi_wready,
  input wire [C_M_AXI_ID_WIDTH-1:0] m_axi_bid,input wire [1:0] m_axi_bresp,input wire m_axi_bvalid,output wire m_axi_bready,
  output wire [C_M_AXI_ID_WIDTH-1:0] m_axi_arid,output wire [C_M_AXI_ADDR_WIDTH-1:0] m_axi_araddr,
  output wire [7:0] m_axi_arlen,output wire [2:0] m_axi_arsize,output wire [1:0] m_axi_arburst,
  output wire m_axi_arvalid,input wire m_axi_arready,
  input wire [C_M_AXI_ID_WIDTH-1:0] m_axi_rid,input wire [C_M_AXI_DATA_WIDTH-1:0] m_axi_rdata,
  input wire [1:0] m_axi_rresp,input wire m_axi_rlast,input wire m_axi_rvalid,output wire m_axi_rready,
  output wire irq,output wire hdk_binding_required
);
  localparam [C_S_AXI_ADDR_WIDTH-1:0] REG_STATUS='h004,REG_DESC='h010,REG_INIT_ADDR='h014,REG_INIT_DATA='h018,REG_FAULT='h01c;
  initial begin
    if(C_M_AXI_ADDR_WIDTH<62) $error("C_M_AXI_ADDR_WIDTH must be at least 62");
    if(C_M_AXI_DATA_WIDTH!=32) $error("ORCUS v2 DMA datapath is 32-bit; C_M_AXI_DATA_WIDTH must be 32");
  end
  reg [C_S_AXI_ADDR_WIDTH-1:0] awaddr_q,araddr_q;
  reg aw_pending,w_pending; reg [31:0] wdata_q; reg [3:0] wstrb_q;
  reg [319:0] descriptor_q; reg [3:0] descriptor_word_index; reg descriptor_valid;
  reg init_valid; reg [10:0] init_addr; reg [31:0] init_data; reg completion_ready;
  wire descriptor_ready,descriptor_error,init_ready,completion_valid,fault_valid;
  wire [63:0] completion_record; wire [3:0] fault_code,debug_state;
  wire [7:0] fault_opcode; wire [10:0] fault_word; wire [1:0] fault_bank; wire [2:0] fault_client;
  wire [61:0] dma_ar_addr,dma_aw_addr; wire [4:0] dma_ar_words,dma_aw_words;
  wire dma_ar_valid,dma_r_ready,dma_aw_valid,dma_w_valid,dma_w_last,dma_b_ready;
  wire [31:0] dma_w_data; wire [63:0] forbidden_intermediate,forbidden_kv; wire traffic_overflow;

  always @(posedge s_axi_aclk) begin
    if(!s_axi_aresetn) begin
      s_axi_awready<=0;s_axi_wready<=0;s_axi_bvalid<=0;s_axi_bresp<=0;aw_pending<=0;w_pending<=0;
      awaddr_q<=0;wdata_q<=0;wstrb_q<=0;s_axi_arready<=0;s_axi_rvalid<=0;s_axi_rdata<=0;s_axi_rresp<=0;
      araddr_q<=0;descriptor_q<=0;descriptor_word_index<=0;descriptor_valid<=0;
      init_valid<=0;init_addr<=0;init_data<=0;completion_ready<=0;
    end else begin
      s_axi_awready<=!aw_pending&&!s_axi_bvalid;s_axi_wready<=!w_pending&&!s_axi_bvalid;
      s_axi_arready<=!s_axi_rvalid;completion_ready<=0;
      if(s_axi_awvalid&&s_axi_awready) begin awaddr_q<=s_axi_awaddr;aw_pending<=1;end
      if(s_axi_wvalid&&s_axi_wready) begin wdata_q<=s_axi_wdata;wstrb_q<=s_axi_wstrb;w_pending<=1;end
      if(aw_pending&&w_pending&&!s_axi_bvalid) begin
        aw_pending<=0;w_pending<=0;s_axi_bvalid<=1;s_axi_bresp<=0;
        if(wstrb_q!=4'hf) s_axi_bresp<=2'b10;
        else case(awaddr_q)
          REG_DESC: if(descriptor_valid) s_axi_bresp<=2'b10;\n          else if(descriptor_word_index<10) begin
            descriptor_q[descriptor_word_index*32+:32]<=wdata_q;
            if(descriptor_word_index==9) begin descriptor_valid<=1;descriptor_word_index<=0;end
            else descriptor_word_index<=descriptor_word_index+1'b1;
          end else s_axi_bresp<=2'b10;
          REG_INIT_ADDR:init_addr<=wdata_q[10:0];
          REG_INIT_DATA:begin init_data<=wdata_q;init_valid<=1;end
          default:s_axi_bresp<=2'b10;
        endcase
      end
      if(descriptor_valid&&descriptor_ready) descriptor_valid<=0;
      if(init_valid&&init_ready) init_valid<=0;
      if(s_axi_bvalid&&s_axi_bready) s_axi_bvalid<=0;
      if(s_axi_arvalid&&s_axi_arready) begin
        araddr_q<=s_axi_araddr;s_axi_rvalid<=1;s_axi_rresp<=0;
        case(s_axi_araddr)
          REG_STATUS:begin s_axi_rdata<={24'd0,debug_state,fault_valid,completion_valid,descriptor_ready,1'b0};if(completion_valid) completion_ready<=1;end
          REG_FAULT:s_axi_rdata<={8'd0,fault_code,fault_opcode,fault_bank,fault_client,fault_word[6:0]};
          default:s_axi_rdata<=0;
        endcase
      end
      if(s_axi_rvalid&&s_axi_rready) s_axi_rvalid<=0;
    end
  end

  assign m_axi_awid={C_M_AXI_ID_WIDTH{1'b0}};
  assign m_axi_awaddr={{(C_M_AXI_ADDR_WIDTH-62){1'b0}},dma_aw_addr};
  assign m_axi_awlen=(dma_aw_words==0)?8'd0:({3'd0,dma_aw_words}-1'b1);
  assign m_axi_awsize=3'd2;assign m_axi_awburst=2'b01;assign m_axi_awvalid=dma_aw_valid;
  assign m_axi_wdata={{(C_M_AXI_DATA_WIDTH-32){1'b0}},dma_w_data};
  assign m_axi_wstrb={C_M_AXI_DATA_WIDTH/8{1'b1}};assign m_axi_wlast=dma_w_last;assign m_axi_wvalid=dma_w_valid;
  assign m_axi_bready=dma_b_ready;assign m_axi_arid={C_M_AXI_ID_WIDTH{1'b0}};
  assign m_axi_araddr={{(C_M_AXI_ADDR_WIDTH-62){1'b0}},dma_ar_addr};
  assign m_axi_arlen=(dma_ar_words==0)?8'd0:({3'd0,dma_ar_words}-1'b1);
  assign m_axi_arsize=3'd2;assign m_axi_arburst=2'b01;assign m_axi_arvalid=dma_ar_valid;assign m_axi_rready=dma_r_ready;

  orcus_v2_top u_orcus(
    .clk(s_axi_aclk),.rst(!s_axi_aresetn),.host_valid(descriptor_valid),.host_ready(descriptor_ready),
    .host_descriptor(descriptor_q),.host_error(descriptor_error),
    .init_enable(init_valid),.init_valid(init_valid),.init_ready(init_ready),.init_global_word_addr(init_addr),.init_data(init_data),
    .dma_ar_valid(dma_ar_valid),.dma_ar_ready(m_axi_arready),.dma_ar_addr(dma_ar_addr),.dma_ar_burst_words(dma_ar_words),
    .dma_r_valid(m_axi_rvalid),.dma_r_ready(dma_r_ready),.dma_r_data(m_axi_rdata[31:0]),.dma_r_last(m_axi_rlast),.dma_r_error(|m_axi_rresp),
    .dma_aw_valid(dma_aw_valid),.dma_aw_ready(m_axi_awready),.dma_aw_addr(dma_aw_addr),.dma_aw_burst_words(dma_aw_words),
    .dma_w_valid(dma_w_valid),.dma_w_ready(m_axi_wready),.dma_w_data(dma_w_data),.dma_w_last(dma_w_last),
    .dma_b_valid(m_axi_bvalid),.dma_b_ready(dma_b_ready),.dma_b_error(|m_axi_bresp),
    .completion_valid(completion_valid),.completion_ready(completion_ready),.completion_record(completion_record),
    .fault_valid(fault_valid),.fault_code(fault_code),.fault_opcode(fault_opcode),.fault_global_word_addr(fault_word),
    .fault_bank(fault_bank),.fault_client(fault_client),.state_debug(debug_state),
    .tile_ingress_valid(),.tile_ingress_ready(1'b1),.tile_ingress_payload(),.tile_ingress_destination(),.tile_ingress_last(),
    .ring_result_valid(),.ring_result_ready(1'b1),.ring_result(),
    .host_dma_read_address_handshakes(),.host_dma_read_bytes(),.host_dma_write_address_handshakes(),.host_dma_write_bytes(),
    .host_initialization_preload_bytes(),.host_allowed_input_ingress_bytes(),.host_final_output_egress_bytes(),
    .host_forbidden_intermediate_bytes(forbidden_intermediate),.host_forbidden_kv_bytes(forbidden_kv),
    .host_traffic_counter_overflow(traffic_overflow)
  );
  assign irq=completion_valid|fault_valid;
  assign hdk_binding_required=1'b1;
endmodule

// Pin the actual HDK release before implementing this adapter. The real
// cl_ports.vh, shell clocks/resets, DDR and DMA/SDE connections are deliberately
// not represented here until that exact release is selected and inspected.
module orcus_v2_aws_f2_hdk_adapter_stub #(
  parameter integer HDK_RELEASE_MAJOR=0,HDK_RELEASE_MINOR=0,HDK_RELEASE_PATCH=0
)(input wire generic_clk,input wire generic_resetn,input wire binding_reviewed,output wire binding_complete);
  assign binding_complete=1'b0;
endmodule
