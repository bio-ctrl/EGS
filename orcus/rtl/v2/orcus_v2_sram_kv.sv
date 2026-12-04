// ORCUS v2 M11.1 — four-bank 8-KiB SRAM with fixed-priority multi-client arbitration.
// M11.0 contract: writes KV append > DMA descriptor load;
// reads compute operand fetch > KV prefix read > DMA status/output.
// Each bank has one synchronous read and one synchronous write port.
// Requesters hold request/address/data stable until their grant is observed.
module orcus_v2_sram_kv (
    input  wire         clk,
    input  wire [7:0]   wr_req,       // [bank*2+0]=KV append, [bank*2+1]=DMA load
    input  wire [71:0]  wr_addr,      // eight packed 9-bit bank-local addresses
    input  wire [255:0] wr_data,      // eight packed 32-bit write words
    output reg  [7:0]   wr_grant,
    input  wire [11:0]  rd_req,       // [bank*3+0]=compute, +1=KV prefix, +2=DMA status
    input  wire [107:0] rd_addr,      // twelve packed 9-bit bank-local addresses
    output reg  [11:0]  rd_grant,
    output wire [383:0] rd_client_data
);
    genvar bank;
    generate
        for (bank = 0; bank < 4; bank = bank + 1) begin : g_bank
            (* ram_style = "block" *) reg [31:0] mem [0:511];
            reg [31:0] client_data [0:2];
            reg [1:0] selected_wr;
            reg [2:0] selected_rd;
            reg [8:0] selected_wr_addr;
            reg [8:0] selected_rd_addr;
            integer i;

            always @* begin
                selected_wr = 2'b00;
                selected_rd = 3'b000;
                selected_wr_addr = 9'd0;
                selected_rd_addr = 9'd0;

                // Fixed write priority: KV append (client 0) > DMA load (client 1).
                if (wr_req[bank*2]) begin
                    selected_wr[0] = 1'b1;
                    selected_wr_addr = wr_addr[(bank*2)*9 +: 9];
                end else if (wr_req[bank*2+1]) begin
                    selected_wr[1] = 1'b1;
                    selected_wr_addr = wr_addr[(bank*2+1)*9 +: 9];
                end

                // Fixed read priority: compute (0) > KV prefix (1) > DMA status (2).
                if (rd_req[bank*3]) begin
                    selected_rd[0] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3)*9 +: 9];
                end else if (rd_req[bank*3+1]) begin
                    selected_rd[1] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3+1)*9 +: 9];
                end else if (rd_req[bank*3+2]) begin
                    selected_rd[2] = 1'b1;
                    selected_rd_addr = rd_addr[(bank*3+2)*9 +: 9];
                end

                // A same-bank, same-word 1R1W collision is prohibited. Fail closed:
                // neither port grants, and the simulation assertion below terminates.
                if (selected_wr != 0 && selected_rd != 0 &&
                    selected_wr_addr == selected_rd_addr) begin
                    selected_wr = 2'b00;
                    selected_rd = 3'b000;
                end
            end

            always @* begin
                wr_grant[bank*2 +: 2] = selected_wr;
                rd_grant[bank*3 +: 3] = selected_rd;
            end

            always @(posedge clk) begin
                if (selected_wr[0])
                    mem[wr_addr[(bank*2)*9 +: 9]] <= wr_data[(bank*2)*32 +: 32];
                else if (selected_wr[1])
                    mem[wr_addr[(bank*2+1)*9 +: 9]] <= wr_data[(bank*2+1)*32 +: 32];

                if (selected_rd[0])
                    client_data[0] <= mem[rd_addr[(bank*3)*9 +: 9]];
                else if (selected_rd[1])
                    client_data[1] <= mem[rd_addr[(bank*3+1)*9 +: 9]];
                else if (selected_rd[2])
                    client_data[2] <= mem[rd_addr[(bank*3+2)*9 +: 9]];
            end

`ifndef SYNTHESIS
            always @(posedge clk) begin
                if ((wr_req[bank*2] || wr_req[bank*2+1]) &&
                    (rd_req[bank*3] || rd_req[bank*3+1] || rd_req[bank*3+2]) &&
                    selected_wr == 0 && selected_rd == 0 &&
                    ((wr_req[bank*2] && rd_req[bank*3] &&
                      wr_addr[(bank*2)*9 +: 9] == rd_addr[(bank*3)*9 +: 9]) ||
                     (wr_req[bank*2] && rd_req[bank*3+1] &&
                      wr_addr[(bank*2)*9 +: 9] == rd_addr[(bank*3+1)*9 +: 9]) ||
                     (wr_req[bank*2] && rd_req[bank*3+2] &&
                      wr_addr[(bank*2)*9 +: 9] == rd_addr[(bank*3+2)*9 +: 9]) ||
                     (wr_req[bank*2+1] && rd_req[bank*3] &&
                      wr_addr[(bank*2+1)*9 +: 9] == rd_addr[(bank*3)*9 +: 9]) ||
                     (wr_req[bank*2+1] && rd_req[bank*3+1] &&
                      wr_addr[(bank*2+1)*9 +: 9] == rd_addr[(bank*3+1)*9 +: 9]) ||
                     (wr_req[bank*2+1] && rd_req[bank*3+2] &&
                      wr_addr[(bank*2+1)*9 +: 9] == rd_addr[(bank*3+2)*9 +: 9])))
                    $fatal(1, "ORCUS v2 SRAM same-address read/write collision prohibited bank=%0d", bank);
            end
`endif

            assign rd_client_data[(bank*3)*32 +: 32] = client_data[0];
            assign rd_client_data[(bank*3+1)*32 +: 32] = client_data[1];
            assign rd_client_data[(bank*3+2)*32 +: 32] = client_data[2];
        end
    endgenerate
endmodule
