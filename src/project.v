/*
 * Moirai, Tiny Tapeout top level.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
module tt_um_moirai (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
  reg [15:0] s1, s2;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin s1 <= 16'h8000; s2 <= 16'h8000; end
    else        begin s1 <= {ui_in, uio_in}; s2 <= s1; end

  wire [15:0] pin_o, pin_oe, active;
  wire        imem_en, spawn_req, spawn_ack, kill_all, clr_flags, mw_req;
  wire [8:0]  imem_addr, spawn_pc, mw_addr;
  wire [31:0] imem_q, mw_data, tx_data, rx_dout;
  wire [1:0]  spawn_frame;
  wire [4:0]  cfg_lat;
  wire [7:0]  cfg_od, tx_din, rx_data;
  wire [3:0]  tx_ne, tx_full, tx_pop, tx_push, rx_ne, rx_full, rx_pop, rx_push, sig;
  wire [19:0] tx_level, rx_level;
  wire        ev_late, ev_spin, ev_ovf, miso;

  moirai_core core (
      .clk(clk), .rst_n(rst_n), .pin_i(s2), .pin_o(pin_o), .pin_oe(pin_oe),
      .cfg_od({8'd0, cfg_od}), .cfg_lat(cfg_lat),
      .imem_en(imem_en), .imem_addr(imem_addr), .imem_q(imem_q),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .kill_all(kill_all),
      .tx_ne(tx_ne), .tx_data(tx_data), .tx_pop(tx_pop),
      .rx_full(rx_full), .rx_push(rx_push), .rx_data(rx_data),
      .ev_late(ev_late), .ev_spin(ev_spin), .ev_ovf(ev_ovf), .sig(sig), .active(active), .now());

  // Host writes use cycles in which no thread fetches, so programs can be
  // replaced while others run.
  wire mw_go = mw_req & ~imem_en;
  moirai_imem imem (.clk(clk), .en(imem_en | mw_go), .we(mw_go),
                    .addr(imem_en ? imem_addr : mw_addr), .din(mw_data), .q(imem_q));

  genvar g;
  generate for (g = 0; g < 4; g = g + 1) begin : ch
    moirai_fifo #(.AW(4)) tx (.clk(clk), .rst_n(rst_n), .clr(kill_all), .push(tx_push[g]), .din(tx_din),
        .pop(tx_pop[g]), .dout(tx_data[8*g +: 8]), .ne(tx_ne[g]), .full(tx_full[g]), .level(tx_level[5*g +: 5]));
    moirai_fifo #(.AW(4)) rx (.clk(clk), .rst_n(rst_n), .clr(kill_all), .push(rx_push[g]), .din(rx_data),
        .pop(rx_pop[g]), .dout(rx_dout[8*g +: 8]), .ne(rx_ne[g]), .full(rx_full[g]), .level(rx_level[5*g +: 5]));
  end endgenerate

  reg [6:0] sticky;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)         sticky <= 7'd0;
    else if (clr_flags) sticky <= 7'd0;
    else                sticky <= sticky | {ev_late, ev_spin, ev_ovf, sig};

  moirai_host host (
      .clk(clk), .rst_n(rst_n), .sck(s2[13]), .csn(s2[15]), .mosi(s2[14]), .miso(miso),
      .kill_all(kill_all), .clr_flags(clr_flags), .cfg_lat(cfg_lat), .cfg_od(cfg_od),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .mw_req(mw_req), .mw_addr(mw_addr), .mw_data(mw_data), .mw_ack(mw_go),
      .tx_push(tx_push), .tx_din(tx_din), .rx_pop(rx_pop), .rx_dout(rx_dout),
      .rx_level(rx_level), .tx_level(tx_level),
      .flags({sticky[6:4], |active, sticky[3:0]}), .active(active));

  assign uio_out = pin_o[7:0];
  assign uio_oe  = pin_oe[7:0];
  assign uo_out  = {miso, (|rx_ne) | (|sticky), pin_o[13:8] & pin_oe[13:8]};

  wire _unused = &{1'b0, ena, tx_full, pin_o[15:14], pin_oe[15:14]};
endmodule
