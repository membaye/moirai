/* SPDX-License-Identifier: Apache-2.0 */
`default_nettype none
// 512 x 32 program memory.  IHP SRAM macro on silicon, IHP's own model in simulation.
module moirai_imem (
    input  wire        clk,
    input  wire        en,
    input  wire        we,
    input  wire [8:0]  addr,
    input  wire [31:0] din,
    output wire [31:0] q
);
`ifdef MOIRAI_BEHAV_RAM
  reg [31:0] m [0:511];
  reg [31:0] r;
  always @(posedge clk) if (en) begin if (we) m[addr] <= din; else r <= m[addr]; end
  assign q = r;
`else
  RM_IHPSG13_1P_512x32_c2_bm_bist sram (
      .A_CLK(clk), .A_MEN(en), .A_WEN(we), .A_REN(~we), .A_ADDR(addr), .A_DIN(din),
      .A_DLY(1'b1), .A_DOUT(q), .A_BM(32'hFFFFFFFF),
      .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
      .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
`endif
endmodule
