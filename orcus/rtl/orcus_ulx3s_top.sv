// ORCUS M9 physical-board top for Radiona ULX3S v2.x/v3.0, ECP5-85F.
module orcus_ulx3s_top (
    input wire clk_25mhz,
    input wire reset_button,
    input wire uart_rx,
    output wire uart_tx,
    output wire [7:0] led
);
    reg [1:0] reset_sync=2'b11;
    always @(posedge clk_25mhz) begin
        if(reset_button) reset_sync<=2'b11;
        else reset_sync<={reset_sync[0],1'b0};
    end
    wire reset=reset_sync[1];

    wire [31:0] awaddr, wdata, araddr, rdata;
    wire [3:0] wstrb;
    wire awvalid, awready, wvalid, wready, bvalid, bready;
    wire arvalid, arready, rvalid, rready, irq;
    wire [1:0] bresp, rresp;
    wire bridge_busy, bridge_error;

    orcus_uart_axi4_lite_bridge #(.CLOCK_HZ(25000000),.BAUD(115200)) u_uart_bridge(
        .clk(clk_25mhz),.reset(reset),.uart_rx(uart_rx),.uart_tx(uart_tx),
        .m_awaddr(awaddr),.m_awvalid(awvalid),.m_awready(awready),
        .m_wdata(wdata),.m_wstrb(wstrb),.m_wvalid(wvalid),.m_wready(wready),
        .m_bresp(bresp),.m_bvalid(bvalid),.m_bready(bready),
        .m_araddr(araddr),.m_arvalid(arvalid),.m_arready(arready),
        .m_rdata(rdata),.m_rresp(rresp),.m_rvalid(rvalid),.m_rready(rready),
        .busy(bridge_busy),.error_sticky(bridge_error)
    );

    orcus_tile_array_2x2 #(.LANES(8),.FIFO_DEPTH(16)) u_array(
        .clk(clk_25mhz),.reset(reset),
        .s_awaddr(awaddr),.s_awvalid(awvalid),.s_awready(awready),
        .s_wdata(wdata),.s_wstrb(wstrb),.s_wvalid(wvalid),.s_wready(wready),
        .s_bresp(bresp),.s_bvalid(bvalid),.s_bready(bready),
        .s_araddr(araddr),.s_arvalid(arvalid),.s_arready(arready),
        .s_rdata(rdata),.s_rresp(rresp),.s_rvalid(rvalid),.s_rready(rready),
        .irq(irq)
    );

    assign led[0]=!reset;
    assign led[1]=bridge_busy;
    assign led[2]=bridge_error;
    assign led[3]=irq;
    assign led[7:4]=4'b0000;
endmodule
