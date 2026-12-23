/* SPDX-License-Identifier: Apache-2.0 */
`default_nettype none
module moirai_fifo #(parameter AW = 4) (
    input  wire        clk, rst_n, clr,
    input  wire        push,
    input  wire [7:0]  din,
    input  wire        pop,
    output wire [7:0]  dout,
    output wire        ne, full,
    output wire [AW:0] level
);
  reg [7:0]  m [0:(1<<AW)-1];
  reg [AW:0] wp, rp;
  integer k;
  assign level = wp - rp;
  assign ne    = (wp != rp);
  assign full  = level[AW];
  assign dout  = m[rp[AW-1:0]];
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      wp <= 0; rp <= 0;
      for (k = 0; k < (1<<AW); k = k + 1) m[k] <= 8'd0;
    end else if (clr) begin
      wp <= 0; rp <= 0;
    end else begin
      if (push & ~full) begin m[wp[AW-1:0]] <= din; wp <= wp + 1'b1; end
      if (pop & ne) rp <= rp + 1'b1;
    end
endmodule
