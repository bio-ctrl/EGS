// ORCUS M9 — 8N1 UART packet bridge to the M5.2 AXI4-Lite-style array register port.
// Packet: A5, opcode(01=write+reply/02=read/81=write-no-reply), address, data, XOR.
// Reply: 5A, AXI_RESP/status, data[7:0..31:24], XOR. One request is outstanding.
module orcus_uart_axi4_lite_bridge #(
    parameter integer CLOCK_HZ = 25000000,
    parameter integer BAUD = 115200,
    parameter integer CLKS_PER_BIT = (CLOCK_HZ + BAUD/2) / BAUD
) (
    input wire clk, input wire reset,
    input wire uart_rx, output wire uart_tx,
    output wire [31:0] m_awaddr, output wire m_awvalid, input wire m_awready,
    output wire [31:0] m_wdata, output wire [3:0] m_wstrb,
    output wire m_wvalid, input wire m_wready,
    input wire [1:0] m_bresp, input wire m_bvalid, output wire m_bready,
    output wire [31:0] m_araddr, output wire m_arvalid, input wire m_arready,
    input wire [31:0] m_rdata, input wire [1:0] m_rresp,
    input wire m_rvalid, output wire m_rready,
    output wire busy, output reg error_sticky
);
    localparam [2:0] ST_RX=3'd0, ST_WRITE=3'd1, ST_WRITE_RESP=3'd2,
                     ST_READ_ADDR=3'd3, ST_READ_RESP=3'd4, ST_REPLY_DELAY=3'd5, ST_REPLY=3'd6;
    localparam integer HALF_BIT=CLKS_PER_BIT/2;
    reg [2:0] state;
    reg [3:0] frame_index;
    reg [7:0] frame [0:8];
    reg [31:0] awaddr_reg, wdata_reg, araddr_reg;
    reg write_no_reply_reg;
    reg awvalid_reg, wvalid_reg, bready_reg, arvalid_reg, rready_reg;
    reg [7:0] reply [0:6];
    reg [2:0] reply_index;
    reg [15:0] reply_delay_count;
    reg [7:0] tx_data;
    reg tx_start;
    wire tx_busy, tx_done;
    wire [7:0] rx_data;
    wire rx_valid, rx_frame_error;

    assign m_awaddr=awaddr_reg;
    assign m_awvalid=awvalid_reg;
    assign m_wdata=wdata_reg;
    assign m_wstrb=4'hf;
    assign m_wvalid=wvalid_reg;
    assign m_bready=bready_reg;
    assign m_araddr=araddr_reg;
    assign m_arvalid=arvalid_reg;
    assign m_rready=rready_reg;
    assign busy=(state!=ST_RX) || (frame_index!=0);

    orcus_uart_rx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_rx(
        .clk(clk),.reset(reset),.serial_in(uart_rx),
        .data_out(rx_data),.data_valid(rx_valid),.frame_error(rx_frame_error));
    orcus_uart_tx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_tx(
        .clk(clk),.reset(reset),.serial_out(uart_tx),
        .data_in(tx_data),.start(tx_start),.busy(tx_busy),.done(tx_done));

    integer n;
    always @(posedge clk) begin
        if(reset) begin
            state<=ST_RX; frame_index<=0;
            awaddr_reg<=0; wdata_reg<=0; araddr_reg<=0;
            awvalid_reg<=0; wvalid_reg<=0; bready_reg<=0;
            write_no_reply_reg<=0;
            arvalid_reg<=0; rready_reg<=0;
            reply_index<=0; reply_delay_count<=0; tx_data<=8'h00; tx_start<=0;
            error_sticky<=0;
            for(n=0;n<9;n=n+1) frame[n]<=0;
            for(n=0;n<7;n=n+1) reply[n]<=0;
        end else begin
            tx_start<=0;
            if(rx_frame_error) error_sticky<=1'b1;
            case(state)
                ST_RX: if(rx_valid) begin
                    if(frame_index==0) begin
                        if(rx_data==8'hA5) begin
                            frame[0]<=rx_data;
                            frame_index<=1;
                        end else error_sticky<=1'b1;
                    end else begin
                        frame[frame_index]<=rx_data;
                        if(frame_index==8) begin
                            frame_index<=0;
                            if((frame[0]^frame[1]^frame[2]^frame[3]^frame[4]^
                                frame[5]^frame[6]^frame[7]^rx_data)==8'h00) begin
                                if(frame[1]==8'h01 || frame[1]==8'h81) begin
                                    write_no_reply_reg<=(frame[1]==8'h81);
                                    awaddr_reg<={16'd0,frame[3],frame[2]};
                                    wdata_reg<={frame[7],frame[6],frame[5],frame[4]};
                                    awvalid_reg<=1; wvalid_reg<=1;
                                    bready_reg<=0; state<=ST_WRITE;
                                end else if(frame[1]==8'h02) begin
                                    araddr_reg<={16'd0,frame[3],frame[2]};
                                    arvalid_reg<=1; rready_reg<=0;
                                    state<=ST_READ_ADDR;
                                end else error_sticky<=1'b1;
                            end else error_sticky<=1'b1;
                        end else frame_index<=frame_index+1'b1;
                    end
                end
                ST_WRITE: begin
                    if(awvalid_reg && m_awready) awvalid_reg<=0;
                    if(wvalid_reg && m_wready) wvalid_reg<=0;
                    if((!awvalid_reg || m_awready) && (!wvalid_reg || m_wready)) begin
                        bready_reg<=1;
                        state<=ST_WRITE_RESP;
                    end
                end
                ST_WRITE_RESP: if(m_bvalid && bready_reg) begin
                    bready_reg<=0;
                    if(m_bresp!=2'b00) error_sticky<=1'b1;
                    if(write_no_reply_reg) begin
                        state<=ST_RX;
                    end else begin
                    reply[0]<=8'h5A;
                    reply[1]<={6'd0,m_bresp};
                    reply[2]<=0; reply[3]<=0; reply[4]<=0; reply[5]<=0;
                    reply[6]<=8'h5A ^ {6'd0,m_bresp};
                    reply_index<=0;
                    reply_delay_count<=HALF_BIT;
                    state<=ST_REPLY_DELAY;
                    end
                end
                ST_READ_ADDR: if(arvalid_reg && m_arready) begin
                    arvalid_reg<=0; rready_reg<=1;
                    state<=ST_READ_RESP;
                end
                ST_READ_RESP: if(m_rvalid && rready_reg) begin
                    rready_reg<=0;
                    reply[0]<=8'h5A;
                    reply[1]<={6'd0,m_rresp};
                    reply[2]<=m_rdata[7:0]; reply[3]<=m_rdata[15:8];
                    reply[4]<=m_rdata[23:16]; reply[5]<=m_rdata[31:24];
                    reply[6]<=8'h5A ^ {6'd0,m_rresp} ^ m_rdata[7:0] ^
                              m_rdata[15:8] ^ m_rdata[23:16] ^ m_rdata[31:24];
                    reply_index<=0;
                    reply_delay_count<=HALF_BIT;
                    state<=ST_REPLY_DELAY;
                end
                ST_REPLY_DELAY: begin
                    if(reply_delay_count!=0) reply_delay_count<=reply_delay_count-1'b1;
                    else state<=ST_REPLY;
                end
                ST_REPLY: begin
                    if(tx_done) begin
                        if(reply_index==6) begin
                            reply_index<=0;
                            state<=ST_RX;
                        end else reply_index<=reply_index+1'b1;
                    end else if(!tx_busy && !tx_start) begin
                        tx_data<=reply[reply_index];
                        tx_start<=1;
                    end
                end
                default: begin
                    state<=ST_RX; frame_index<=0; error_sticky<=1'b1;
                end
            endcase
        end
    end

`ifndef SYNTHESIS
    initial begin
        if(CLKS_PER_BIT<8) $fatal(1,"UART CLKS_PER_BIT must be >= 8");
        if(BAUD!=115200) $display("NOTE: UART baud override %0d",BAUD);
    end
`endif
endmodule

module orcus_uart_rx #(
    parameter integer CLKS_PER_BIT=217
) (
    input wire clk, input wire reset, input wire serial_in,
    output reg [7:0] data_out, output reg data_valid, output reg frame_error
);
    localparam [1:0] RX_IDLE=0, RX_START=1, RX_DATA=2, RX_STOP=3;
    localparam integer HALF_BIT=CLKS_PER_BIT/2;
    reg [1:0] state;
    reg [15:0] count;
    reg [2:0] bit_index;
    reg [7:0] shift;
    reg sync_meta, sync_rx;
    always @(posedge clk) begin
        sync_meta<=serial_in;
        sync_rx<=sync_meta;
    end
    always @(posedge clk) begin
        if(reset) begin
            state<=RX_IDLE; count<=0; bit_index<=0; shift<=0;
            data_out<=0; data_valid<=0; frame_error<=0;
        end else begin
            data_valid<=0; frame_error<=0;
            case(state)
                RX_IDLE: if(!sync_rx) begin
                    count<=HALF_BIT; state<=RX_START;
                end
                RX_START: if(count!=0) count<=count-1'b1;
                    else if(!sync_rx) begin
                        bit_index<=0; count<=CLKS_PER_BIT-1; state<=RX_DATA;
                    end else state<=RX_IDLE;
                RX_DATA: if(count!=0) count<=count-1'b1;
                    else begin
                        shift[bit_index]<=sync_rx;
                        count<=CLKS_PER_BIT-1;
                        if(bit_index==7) state<=RX_STOP;
                        else bit_index<=bit_index+1'b1;
                    end
                RX_STOP: if(count!=0) count<=count-1'b1;
                    else begin
                        if(sync_rx) begin data_out<=shift; data_valid<=1; end
                        else frame_error<=1;
                        state<=RX_IDLE;
                    end
                default: state<=RX_IDLE;
            endcase
        end
    end
endmodule

module orcus_uart_tx #(
    parameter integer CLKS_PER_BIT=217
) (
    input wire clk, input wire reset, output reg serial_out,
    input wire [7:0] data_in, input wire start,
    output wire busy, output reg done
);
    localparam [1:0] TX_IDLE=0, TX_START=1, TX_DATA=2, TX_STOP=3;
    reg [1:0] state;
    reg [15:0] count;
    reg [2:0] bit_index;
    reg [7:0] shift;
    assign busy=(state!=TX_IDLE);
    always @(posedge clk) begin
        if(reset) begin
            state<=TX_IDLE; count<=0; bit_index<=0;
            shift<=0; serial_out<=1; done<=0;
        end else begin
            done<=0;
            case(state)
                TX_IDLE: begin
                    serial_out<=1;
                    if(start) begin
                        shift<=data_in; serial_out<=0;
                        count<=CLKS_PER_BIT-1; state<=TX_START;
                    end
                end
                TX_START: if(count!=0) count<=count-1'b1;
                    else begin
                        serial_out<=shift[0]; bit_index<=0;
                        count<=CLKS_PER_BIT-1; state<=TX_DATA;
                    end
                TX_DATA: if(count!=0) count<=count-1'b1;
                    else if(bit_index==7) begin
                        serial_out<=1; count<=CLKS_PER_BIT-1; state<=TX_STOP;
                    end else begin
                        bit_index<=bit_index+1'b1;
                        serial_out<=shift[bit_index+1'b1];
                        count<=CLKS_PER_BIT-1;
                    end
                TX_STOP: if(count!=0) count<=count-1'b1;
                    else begin state<=TX_IDLE; done<=1; serial_out<=1; end
                default: begin state<=TX_IDLE; serial_out<=1; end
            endcase
        end
    end
endmodule
