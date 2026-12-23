/* SPDX-License-Identifier: Apache-2.0 */
`default_nettype none
// 512 x 32 single-port memory with a bit mask on writes.
// IHP SRAM macro on silicon, a plain array when MOIRAI_BEHAV_RAM is defined.
module moirai_ram (
    input  wire        clk,
    input  wire        en,
    input  wire        we,
    input  wire [8:0]  addr,
    input  wire [31:0] din,
    input  wire [31:0] bm,
    output wire [31:0] q
);
`ifdef MOIRAI_BEHAV_RAM
  reg [31:0] m [0:511];
  reg [31:0] r;
  always @(posedge clk) if (en) begin
    if (we) m[addr] <= (m[addr] & ~bm) | (din & bm);
    else    r <= m[addr];
  end
  assign q = r;
`else
  RM_IHPSG13_1P_512x32_c2_bm_bist sram (
      .A_CLK(clk), .A_MEN(en), .A_WEN(we), .A_REN(~we), .A_ADDR(addr), .A_DIN(din),
      .A_DLY(1'b1), .A_DOUT(q), .A_BM(bm),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
`endif
endmodule
