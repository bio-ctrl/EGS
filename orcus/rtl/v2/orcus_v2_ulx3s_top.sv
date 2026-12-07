// PROPRIETARY AND CONFIDENTIAL — EGS / ORCUS IN-HOUSE IP.
// M11.6 requested board top-name adapter.
// Physical pin contract: boards/ulx3s/ulx3s_v20.lpf
// Device: LFE5U-85F-6BG381C, CABGA381, 25 MHz, FTDI UART on L4/M1.
// UART framing and host-memory aperture are implemented by the already-reviewed
// orcus_v2_ulx3s85f_top. This top-name adapter deliberately delegates to that
// implementation so there is exactly one UART protocol implementation to verify.
// This is a source integration artifact, not a physical board validation receipt.
module orcus_v2_ulx3s_top (
    input  wire       clk_25mhz,
    input  wire       reset_button,
    input  wire       uart_rx,
    output wire       uart_tx,
    output wire [7:0] led
);
    orcus_v2_ulx3s85f_top u_board_shell (
        .clk_25mhz(clk_25mhz),
        .reset_button(reset_button),
        .uart_rx(uart_rx),
        .uart_tx(uart_tx),
        .led(led)
    );
endmodule
