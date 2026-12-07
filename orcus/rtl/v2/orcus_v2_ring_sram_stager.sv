// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
 // Intended exclusive owner: EGS, Inc.; formal IP assignment to be executed upon incorporation.
 // No open-source or public redistribution license is granted. All rights reserved.
 // Rev 1.5.3: commits accepted ring receive flits to the destination Bank-1 span.
 // Bank-1 write client 0 is reserved for this internal staging adapter.
module orcus_v2_ring_sram_stager (
    input  wire         clk,
    input  wire         rst,
    input  wire         start,
    input  wire [61:0]  destination_byte_address,
    input  wire [7:0]   destination_tile,
    input  wire [15:0]  word_count,
    input  wire         rx_valid,
    input  wire [31:0]  rx_payload,
    input  wire [1:0]   rx_destination,
    input  wire         rx_last,
    output wire         rx_ready,
    input  wire [7:0]   wr_grant,
    output reg  [7:0]   wr_req,
    output reg  [71:0]  wr_addr,
    output reg  [255:0] wr_data,
    output reg          error
);
    reg active;
    reg [8:0] base_row;
    reg [8:0] word_index;
    reg [15:0] length_q;
    reg [1:0] tile_q;
    wire [62:0] destination_end =
        {1'b0,destination_byte_address} + ({47'd0,word_count} << 2);
    wire metadata_bad = (rx_destination != tile_q) ||
                        (rx_last != (word_index == length_q - 1'b1));
    assign rx_ready = active && rx_valid && (metadata_bad || wr_grant[2]);

    always @* begin
        wr_req = 8'd0;
        wr_addr = 72'd0;
        wr_data = 256'd0;
        if (active && rx_valid && !metadata_bad) begin
            wr_req[2] = 1'b1;
            wr_addr[18 +: 9] = base_row + word_index[8:0];
            wr_data[64 +: 32] = rx_payload;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            active <= 1'b0;
            base_row <= 0;
            word_index <= 0;
            length_q <= 0;
            tile_q <= 0;
            error <= 1'b0;
        end else begin
            error <= 1'b0;
            if (start) begin
                if (active || word_count == 0 || word_count > 256 ||
                    destination_byte_address[1:0] != 0 ||
                    destination_byte_address < 2048 ||
                    destination_end > 63'd4096 ||
                    destination_tile > 3) begin
                    error <= 1'b1;
                    active <= 1'b0;
                end else begin
                    active <= 1'b1;
                    base_row <= (destination_byte_address - 2048) >> 2;
                    word_index <= 0;
                    length_q <= word_count;
                    tile_q <= destination_tile[1:0];
                end
            end else if (active && rx_valid && metadata_bad) begin
                error <= 1'b1;
                active <= 1'b0;
            end else if (active && rx_valid && wr_grant[2]) begin
                if (word_index == length_q - 1'b1) begin
                    active <= 1'b0;
                end else begin
                    word_index <= word_index + 1'b1;
                end
            end
        end
    end
endmodule
