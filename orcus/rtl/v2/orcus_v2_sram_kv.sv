// ORCUS v2 M11.1 — four-bank 8-KiB local SRAM, inherited M4.2 1R1W semantics.
// Each bank exposes exactly one synchronous read port and one synchronous write
// port. There is no multi-client arbiter in this first cut: requester arbitration
// remains OPEN until a validated client set and fairness contract are specified.
module orcus_v2_sram_kv (
    input  wire         clk,
    input  wire [3:0]   bank_wr_en,
    input  wire [35:0]  bank_wr_addr,
    input  wire [127:0] bank_wr_data,
    input  wire [3:0]   bank_rd_en,
    input  wire [35:0]  bank_rd_addr,
    output wire [127:0] bank_rd_data
);
    genvar bank;
    generate
        for (bank = 0; bank < 4; bank = bank + 1) begin : g_bank
            (* ram_style = "block" *) reg [31:0] mem [0:511];
            reg [31:0] rd_data;

            wire [8:0] wr_addr = bank_wr_addr[bank*9 +: 9];
            wire [8:0] rd_addr = bank_rd_addr[bank*9 +: 9];

            // M4.2 behavior: registered synchronous read, output holds when
            // read enable is low, and independent-address 1R1W may overlap on
            // one edge. Same-address read/write is prohibited; no primitive
            // collision mode is assumed. Contents are intentionally not reset.
            always @(posedge clk) begin
                if (bank_wr_en[bank])
                    mem[wr_addr] <= bank_wr_data[bank*32 +: 32];
                if (bank_rd_en[bank])
                    rd_data <= mem[rd_addr];
            end

`ifndef SYNTHESIS
            always @(posedge clk) begin
                if (bank_wr_en[bank] && bank_rd_en[bank] && (wr_addr == rd_addr))
                    $fatal(1, "ORCUS v2 SRAM bank %0d same-address read/write collision is prohibited", bank);
            end
`endif
            assign bank_rd_data[bank*32 +: 32] = rd_data;
        end
    endgenerate
endmodule
