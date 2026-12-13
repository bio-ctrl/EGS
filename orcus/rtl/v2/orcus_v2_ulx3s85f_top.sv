// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// M11.6 ULX3S-85F board shell. UART protocol is documented in
// docs/ORCUS_M11_6_PLATFORM_PORTS.md. This wrapper is not a physical bring-up receipt.
module orcus_v2_ulx3s85f_top (
    input  wire       clk_25mhz,
    input  wire       reset_button,
    input  wire       uart_rx,
    output wire       uart_tx,
    output wire [7:0] led
);
    localparam integer CLK_HZ = 25000000;
    localparam integer BAUD = 115200;
    localparam [61:0] INPUT_BASE = 62'h0000000000100000;
    localparam [61:0] OUTPUT_BASE = 62'h0000000000400000;
    localparam integer WINDOW_WORDS = 8192;

    reg [1:0] reset_sync = 2'b11;
    always @(posedge clk_25mhz) begin
        if (reset_button) reset_sync <= 2'b11;
        else reset_sync <= {reset_sync[0],1'b0};
    end
    wire rst = reset_sync[1];

    wire rx_valid;
    wire [7:0] rx_data;
    wire tx_ready;
    reg tx_valid;
    reg [7:0] tx_data;
    orcus_m11_6_uart_rx #(.CLOCK_HZ(CLK_HZ),.BAUD(BAUD)) u_rx(
        .clk(clk_25mhz),.rst(rst),.serial_in(uart_rx),
        .data_valid(rx_valid),.data_out(rx_data)
    );
    orcus_m11_6_uart_tx #(.CLOCK_HZ(CLK_HZ),.BAUD(BAUD)) u_tx(
        .clk(clk_25mhz),.rst(rst),.data_valid(tx_valid),
        .data_in(tx_data),.ready(tx_ready),.serial_out(uart_tx)
    );

    reg [319:0] descriptor_q;
    reg host_valid_q;
    wire host_ready, host_error;
    reg init_enable_q, init_valid_q;
    reg [10:0] init_addr_q;
    reg [31:0] init_data_q;
    wire init_ready;

    reg [7:0] command_q;
    reg [5:0] rx_state;
    reg [5:0] byte_index;
    reg [61:0] address_q;
    reg [31:0] word_q;
    reg [79:0] response_shift;
    reg [3:0] response_count;
    reg mem_write_pending;
    reg mem_read_pending;
    reg init_pending;
    reg completion_poll_pending;
    reg completion_ready_q;
    wire completion_valid;
    wire [63:0] completion_record;
    wire fault_valid;
    wire [3:0] fault_code;
    wire [7:0] fault_opcode;
    wire [10:0] fault_global_word_addr;
    wire [1:0] fault_bank;
    wire [2:0] fault_client;
    wire [3:0] state_debug;

    wire dma_ar_valid, dma_r_ready;
    wire [61:0] dma_ar_addr;
    wire [4:0] dma_ar_burst_words;
    wire dma_aw_valid, dma_w_valid, dma_w_last, dma_b_ready;
    wire [61:0] dma_aw_addr;
    wire [4:0] dma_aw_burst_words;
    wire [31:0] dma_w_data;

    (* ram_style = "block" *) reg [31:0] host_mem [0:16383];
    reg rd_active;
    reg rd_data_valid_q;
    reg [31:0] dma_r_data_q;
    reg [61:0] rd_addr_q;
    reg [5:0] rd_remaining;
    reg rd_error_q;
    reg wr_active;
    reg [61:0] wr_addr_q;
    reg [5:0] wr_remaining;
    reg wr_error_q;
    reg b_valid_q;
    reg [31:0] uart_r_data_q;
    reg mem_read_wait_q;

    function [14:0] map_host_address;
        input [61:0] address;
        begin
            if ((address >= INPUT_BASE) &&
                (address < INPUT_BASE + (WINDOW_WORDS * 4)))
                map_host_address = (address - INPUT_BASE) >> 2;
            else if ((address >= OUTPUT_BASE) &&
                     (address < OUTPUT_BASE + (WINDOW_WORDS * 4)))
                map_host_address = WINDOW_WORDS + ((address - OUTPUT_BASE) >> 2);
            else
                map_host_address = 15'h7fff;
        end
    endfunction

    wire [14:0] dma_rd_index = map_host_address(rd_addr_q);
    wire [14:0] dma_wr_index = map_host_address(wr_addr_q);
    wire [14:0] uart_mem_index = map_host_address(address_q);

    wire port_a_we = dma_w_valid && dma_w_ready && (dma_wr_index != 15'h7fff);
    wire port_b_we = mem_write_pending && (uart_mem_index != 15'h7fff);
    wire host_we = port_a_we || port_b_we;
    wire [13:0] host_addr = port_b_we ? uart_mem_index[13:0] : (mem_read_pending ? uart_mem_index[13:0] : (port_a_we ? dma_wr_index[13:0] : dma_rd_index[13:0]));
    wire [31:0] host_wdata = port_b_we ? word_q : dma_w_data;
    reg [31:0] host_rdata_q;
    always @(posedge clk_25mhz) begin
        if (host_we) host_mem[host_addr] <= host_wdata;
        host_rdata_q <= host_mem[host_addr];
    end
    wire [31:0] dma_r_data_q = host_rdata_q;
    wire [31:0] uart_r_data_q = host_rdata_q;

    wire [31:0] dma_r_data = rd_error_q ? 32'd0 : dma_r_data_q;
    wire dma_ar_ready = !rd_active;
    wire dma_r_valid = rd_active && rd_data_valid_q;
    wire dma_r_last = dma_r_valid && (rd_remaining == 1);
    wire dma_r_error = rd_error_q;
    wire dma_aw_ready = !wr_active && !b_valid_q;
    wire dma_w_ready = wr_active;
    wire dma_b_valid = b_valid_q;
    wire dma_b_error = wr_error_q;

    always @(posedge clk_25mhz) begin
        if (rst) begin
            rd_active <= 1'b0;
            rd_data_valid_q <= 1'b0;
            rd_addr_q <= 0;
            rd_remaining <= 0;
            rd_error_q <= 0;
            wr_active <= 1'b0;
            wr_addr_q <= 0;
            wr_remaining <= 0;
            wr_error_q <= 0;
            b_valid_q <= 1'b0;
        end else begin
            if (dma_ar_valid && dma_ar_ready) begin
                rd_active <= 1'b1;
                rd_data_valid_q <= 1'b0;
                rd_addr_q <= dma_ar_addr;
                rd_remaining <= (dma_ar_burst_words == 0) ? 6'd1 : {1'b0,dma_ar_burst_words};
                rd_error_q <= (map_host_address(dma_ar_addr) == 15'h7fff);
            end else if (rd_active && !rd_data_valid_q) begin
                rd_data_valid_q <= 1'b1;
            end else if (dma_r_valid && dma_r_ready) begin
                if (rd_remaining <= 1) begin
                    rd_active <= 1'b0;
                    rd_data_valid_q <= 1'b0;
                    rd_remaining <= 0;
                end else begin
                    rd_data_valid_q <= 1'b0;
                    rd_remaining <= rd_remaining - 1'b1;
                    rd_addr_q <= rd_addr_q + 4;
                end
            end
            if (dma_aw_valid && dma_aw_ready) begin
                wr_active <= 1'b1;
                wr_addr_q <= dma_aw_addr;
                wr_remaining <= (dma_aw_burst_words == 0) ? 6'd1 : {1'b0,dma_aw_burst_words};
                wr_error_q <= (map_host_address(dma_aw_addr) == 15'h7fff);
            end
            if (dma_w_valid && dma_w_ready) begin
                if (dma_wr_index == 15'h7fff)
                    wr_error_q <= 1'b1;
                if (wr_remaining <= 1) begin
                    wr_active <= 1'b0;
                    wr_remaining <= 0;
                    b_valid_q <= 1'b1;
                end else begin
                    wr_remaining <= wr_remaining - 1'b1;
                    wr_addr_q <= wr_addr_q + 4;
                end
            end
            if (dma_b_valid && dma_b_ready)
                b_valid_q <= 1'b0;
        end
    end


    wire tile_ingress_valid, ring_result_valid;
    wire [31:0] tile_ingress_payload;
    wire [1:0] tile_ingress_destination;
    wire tile_ingress_last;
    wire [79:0] ring_result;
    wire [63:0] host_dma_read_address_handshakes, host_dma_read_bytes;
    wire [63:0] host_dma_write_address_handshakes, host_dma_write_bytes;
    wire [63:0] host_initialization_preload_bytes, host_allowed_input_ingress_bytes;
    wire [63:0] host_final_output_egress_bytes, host_forbidden_intermediate_bytes;
    wire [63:0] host_forbidden_kv_bytes;
    wire host_traffic_counter_overflow;

    orcus_v2_top u_orcus (
        .clk(clk_25mhz),.rst(rst),
        .host_valid(host_valid_q),.host_ready(host_ready),
        .host_descriptor(descriptor_q),.host_error(host_error),
        .init_enable(init_enable_q),.init_valid(init_valid_q),.init_ready(init_ready),
        .init_global_word_addr(init_addr_q),.init_data(init_data_q),
        .dma_ar_valid(dma_ar_valid),.dma_ar_ready(dma_ar_ready),
        .dma_ar_addr(dma_ar_addr),.dma_ar_burst_words(dma_ar_burst_words),
        .dma_r_valid(dma_r_valid),.dma_r_ready(dma_r_ready),
        .dma_r_data(dma_r_data),.dma_r_last(dma_r_last),.dma_r_error(dma_r_error),
        .dma_aw_valid(dma_aw_valid),.dma_aw_ready(dma_aw_ready),
        .dma_aw_addr(dma_aw_addr),.dma_aw_burst_words(dma_aw_burst_words),
        .dma_w_valid(dma_w_valid),.dma_w_ready(dma_w_ready),
        .dma_w_data(dma_w_data),.dma_w_last(dma_w_last),
        .dma_b_valid(dma_b_valid),.dma_b_ready(dma_b_ready),.dma_b_error(dma_b_error),
        .completion_valid(completion_valid),.completion_ready(completion_ready_q),
        .completion_record(completion_record),
        .fault_valid(fault_valid),.fault_code(fault_code),.fault_opcode(fault_opcode),
        .fault_global_word_addr(fault_global_word_addr),.fault_bank(fault_bank),
        .fault_client(fault_client),.state_debug(state_debug),
        .tile_ingress_valid(tile_ingress_valid),.tile_ingress_ready(1'b1),
        .tile_ingress_payload(tile_ingress_payload),
        .tile_ingress_destination(tile_ingress_destination),.tile_ingress_last(tile_ingress_last),
        .ring_result_valid(ring_result_valid),.ring_result_ready(1'b1),.ring_result(ring_result),
        .host_dma_read_address_handshakes(host_dma_read_address_handshakes),
        .host_dma_read_bytes(host_dma_read_bytes),
        .host_dma_write_address_handshakes(host_dma_write_address_handshakes),
        .host_dma_write_bytes(host_dma_write_bytes),
        .host_initialization_preload_bytes(host_initialization_preload_bytes),
        .host_allowed_input_ingress_bytes(host_allowed_input_ingress_bytes),
        .host_final_output_egress_bytes(host_final_output_egress_bytes),
        .host_forbidden_intermediate_bytes(host_forbidden_intermediate_bytes),
        .host_forbidden_kv_bytes(host_forbidden_kv_bytes),
        .host_traffic_counter_overflow(host_traffic_counter_overflow)
    );

    // UART command protocol:
    // A5 01 + 40 descriptor bytes; A5 02 + 8-byte IOVA + 4-byte word;
    // A5 03 + 8-byte IOVA; A5 04 + 2-byte global word + 4-byte word;
    // A5 05 polls completion. All multi-byte values are little-endian.
    always @(posedge clk_25mhz) begin
        if (rst) begin
            rx_state <= 0;
            byte_index <= 0;
            command_q <= 0;
            address_q <= 0;
            word_q <= 0;
            descriptor_q <= 0;
            host_valid_q <= 0;
            init_enable_q <= 0;
            init_valid_q <= 0;
            init_addr_q <= 0;
            init_data_q <= 0;
            response_shift <= 0;
            response_count <= 0;
            tx_valid <= 0;
            tx_data <= 0;
            mem_write_pending <= 0;
            mem_read_pending <= 0;
            mem_read_wait_q <= 0;
            init_pending <= 0;
            completion_poll_pending <= 0;
            completion_ready_q <= 0;
        end else begin
            completion_ready_q <= 1'b0;
            tx_valid <= (response_count != 0);
            tx_data <= response_shift[7:0];
            if (tx_valid && tx_ready) begin
                response_shift <= response_shift >> 8;
                response_count <= response_count - 1'b1;
            end

            if (host_valid_q && host_ready) begin
                host_valid_q <= 1'b0;
                response_shift <= host_error ? {72'd0,8'he1} : {72'd0,8'h81};
                response_count <= 1;
            end
            if (mem_write_pending) begin
                mem_write_pending <= 1'b0;
                if (uart_mem_index != 15'h7fff) begin
                    response_shift <= {72'd0,8'h82};
                end else response_shift <= {72'd0,8'he2};
                response_count <= 1;
            end
            if (mem_read_pending) begin
                mem_read_pending <= 1'b0;
                mem_read_wait_q <= 1'b1;
            end
            if (mem_read_wait_q) begin
                mem_read_wait_q <= 1'b0;
                if (uart_mem_index != 15'h7fff)
                    response_shift <= {40'd0,uart_r_data_q,8'h83};
                else response_shift <= {40'd0,32'd0,8'he3};
                response_count <= 5;
            end
            if (init_pending) begin
                init_enable_q <= 1'b1;
                init_valid_q <= 1'b1;
                if (init_ready) begin
                    init_enable_q <= 1'b0;
                    init_valid_q <= 1'b0;
                    init_pending <= 1'b0;
                    response_shift <= {72'd0,8'h84};
                    response_count <= 1;
                end
            end
            if (completion_poll_pending) begin
                completion_poll_pending <= 1'b0;
                if (completion_valid) begin
                    completion_ready_q <= 1'b1;
                    response_shift <= {8'd0,completion_record,8'h85};
                    response_count <= 9;
                end else begin
                    response_shift <= {72'd0,8'h00};
                    response_count <= 1;
                end
            end

            if (rx_valid && (response_count == 0) && !host_valid_q &&
                !init_pending && !mem_write_pending && !mem_read_pending && !mem_read_wait_q) begin
                case (rx_state)
                    0: if (rx_data == 8'ha5) rx_state <= 1;
                    1: begin
                        command_q <= rx_data;
                        byte_index <= 0;
                        case (rx_data)
                            8'h01: rx_state <= 2;
                            8'h02: rx_state <= 3;
                            8'h03: rx_state <= 4;
                            8'h04: rx_state <= 5;
                            8'h05: begin rx_state <= 0; completion_poll_pending <= 1'b1; end
                            default: begin rx_state <= 0; response_shift <= {72'd0,8'hee}; response_count <= 1; end
                        endcase
                    end
                    2: begin
                        descriptor_q[byte_index*8 +: 8] <= rx_data;
                        if (byte_index == 39) begin host_valid_q <= 1'b1; rx_state <= 0; end
                        else byte_index <= byte_index + 1'b1;
                    end
                    3: begin
                        if (byte_index < 8) address_q[byte_index*8 +: 8] <= rx_data;
                        else word_q[(byte_index-8)*8 +: 8] <= rx_data;
                        if (byte_index == 11) begin mem_write_pending <= 1'b1; rx_state <= 0; end
                        else byte_index <= byte_index + 1'b1;
                    end
                    4: begin
                        address_q[byte_index*8 +: 8] <= rx_data;
                        if (byte_index == 7) begin mem_read_pending <= 1'b1; rx_state <= 0; end
                        else byte_index <= byte_index + 1'b1;
                    end
                    5: begin
                        if (byte_index == 0) init_addr_q[7:0] <= rx_data;
                        else if (byte_index == 1) init_addr_q[10:8] <= rx_data[2:0];
                        else init_data_q[(byte_index-2)*8 +: 8] <= rx_data;
                        if (byte_index == 5) begin init_pending <= 1'b1; rx_state <= 0; end
                        else byte_index <= byte_index + 1'b1;
                    end
                    default: rx_state <= 0;
                endcase
            end
        end
    end

    assign led[0] = !rst;
    assign led[1] = (state_debug != 4'd1);
    assign led[2] = fault_valid | host_error;
    assign led[3] = completion_valid;
    assign led[7:4] = state_debug;

endmodule

module orcus_m11_6_uart_rx #(
    parameter integer CLOCK_HZ = 25000000,
    parameter integer BAUD = 115200
) (
    input wire clk, input wire rst, input wire serial_in,
    output reg data_valid, output reg [7:0] data_out
);
    localparam integer BIT_TICKS = CLOCK_HZ / BAUD;
    reg [15:0] count;
    reg [3:0] bit_index;
    reg [7:0] shift;
    reg active;
    always @(posedge clk) begin
        if (rst) begin count<=0; bit_index<=0; shift<=0; active<=0; data_valid<=0; data_out<=0; end
        else begin
            data_valid <= 1'b0;
            if (!active) begin
                if (!serial_in) begin active<=1'b1; count<=BIT_TICKS + (BIT_TICKS/2); bit_index<=0; end
            end else if (count > 1) count <= count - 1'b1;
            else begin
                count <= BIT_TICKS - 1;
                if (bit_index < 8) begin shift[bit_index] <= serial_in; bit_index<=bit_index+1'b1; end
                else begin active<=1'b0; data_out<=shift; data_valid<=1'b1; end
            end
        end
    end
endmodule

module orcus_m11_6_uart_tx #(
    parameter integer CLOCK_HZ = 25000000,
    parameter integer BAUD = 115200
) (
    input wire clk, input wire rst, input wire data_valid,
    input wire [7:0] data_in, output wire ready, output reg serial_out
);
    localparam integer BIT_TICKS = CLOCK_HZ / BAUD;
    reg [15:0] count;
    reg [3:0] bit_index;
    reg [9:0] shift;
    reg busy;
    assign ready = !busy;
    always @(posedge clk) begin
        if (rst) begin count<=0; bit_index<=0; shift<=10'h3ff; busy<=0; serial_out<=1'b1; end
        else if (!busy) begin
            serial_out<=1'b1;
            if (data_valid) begin shift<={1'b1,data_in,1'b0}; count<=BIT_TICKS-1; bit_index<=0; busy<=1'b1; serial_out<=1'b0; end
        end else if (count > 0) count<=count-1'b1;
        else begin
            if (bit_index < 9) begin
                shift <= {1'b1,shift[9:1]};
                serial_out <= shift[1];
                bit_index <= bit_index + 1'b1;
                count <= BIT_TICKS-1;
            end else begin busy<=0; serial_out<=1'b1; end
        end
    end
endmodule
