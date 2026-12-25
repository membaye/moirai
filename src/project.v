/*
 * Moirai, Tiny Tapeout top level.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
// Depth of the four host-to-thread FIFOs is 2**MOIRAI_FIFO_AW bytes.
`ifndef MOIRAI_FIFO_AW
`define MOIRAI_FIFO_AW 4
`endif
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
  // Reset takes hold at once and lets go on a clock edge, so every flop leaves
  // reset in the same cycle whatever the pad does.
  reg [1:0] rsync;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) rsync <= 2'b00;
    else        rsync <= {rsync[0], 1'b1};
  wire rst = rsync[1];                      // active low, like rst_n

  reg [15:0] s1, s2;
  always @(posedge clk or negedge rst)
    if (!rst) begin s1 <= 16'h8000; s2 <= 16'h8000; end
    else      begin s1 <= {ui_in, uio_in}; s2 <= s1; end

  wire [15:0] pin_o, pin_oe, active, cfg_maska, cfg_maskb;
  wire        imem_en, dmem_en, dmem_we, spawn_req, spawn_ack, kill_all, clr_flags, mw_req;
  wire [8:0]  imem_addr, dmem_addr, spawn_pc, mw_addr, cfg_split, cfg_post, h_ptr, wp, rp;
  wire [31:0] imem_q, dmem_q, dmem_d, dmem_bm, mw_data, tx_data, h_q;
  wire [1:0]  spawn_frame;
  wire [4:0]  cfg_lat, max_lag;
  wire [7:0]  cfg_od, tx_din;
  wire [3:0]  tx_ne, tx_full, tx_pop, tx_push, sig;
  wire [19:0] tx_level;
  wire        ev_late, ev_spin, miso, cfg_wrap, cfg_det, cfg_mark;
  wire        h_reset, h_arm, h_freeze, h_rp_set, h_addr_set, h_next, h_wr, h_wr_ack;
  wire        frozen, trig, ovf, dropped;

  moirai_sys sys (
      .clk(clk), .rst_n(rst), .pin_i(s2), .pin_o(pin_o), .pin_oe(pin_oe),
      .cfg_od({8'd0, cfg_od}), .cfg_lat(cfg_lat),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .kill_all(kill_all), .clr_stat(clr_flags),
      .tx_ne(tx_ne), .tx_data(tx_data), .tx_pop(tx_pop),
      .imem_en(imem_en), .imem_addr(imem_addr), .imem_q(imem_q),
      .dmem_en(dmem_en), .dmem_we(dmem_we), .dmem_addr(dmem_addr), .dmem_d(dmem_d), .dmem_bm(dmem_bm),
      .dmem_q(dmem_q),
      .cfg_maska(cfg_maska), .cfg_maskb(cfg_maskb), .cfg_wrap(cfg_wrap), .cfg_det(cfg_det),
      .cfg_mark(cfg_mark), .cfg_split(cfg_split), .cfg_post(cfg_post),
      .h_reset(h_reset), .h_arm(h_arm), .h_freeze(h_freeze), .h_rp_set(h_rp_set),
      .h_addr_set(h_addr_set), .h_ptr(h_ptr), .h_wr(h_wr), .h_wdata(mw_data), .h_wr_ack(h_wr_ack),
      .h_next(h_next), .h_q(h_q), .wp(wp), .rp(rp), .frozen(frozen), .trig(trig),
      .ovf(ovf), .dropped(dropped),
      .ev_late(ev_late), .ev_spin(ev_spin), .sig(sig), .active(active), .max_lag(max_lag));

  // Program memory.  Host writes use cycles in which no thread fetches, so
  // programs can be replaced while others run.
  wire mw_go = mw_req & ~imem_en;
  moirai_ram imem (.clk(clk), .en(imem_en | mw_go), .we(mw_go),
                   .addr(imem_en ? imem_addr : mw_addr), .din(mw_data), .bm(32'hFFFFFFFF), .q(imem_q));

  // Trace and data memory.
  moirai_ram dmem (.clk(clk), .en(dmem_en), .we(dmem_we),
                   .addr(dmem_addr), .din(dmem_d), .bm(dmem_bm), .q(dmem_q));

  // Host-to-thread FIFOs.  The other direction goes through the trace memory.
  wire [`MOIRAI_FIFO_AW:0] lvl [0:3];
  genvar g;
  generate for (g = 0; g < 4; g = g + 1) begin : ch
    moirai_fifo #(.AW(`MOIRAI_FIFO_AW)) tx (.clk(clk), .rst_n(rst), .clr(kill_all), .push(tx_push[g]), .din(tx_din),
        .pop(tx_pop[g]), .dout(tx_data[8*g +: 8]), .ne(tx_ne[g]), .full(tx_full[g]), .level(lvl[g]));
    if (`MOIRAI_FIFO_AW == 4) begin : l16 assign tx_level[5*g +: 5] = lvl[g]; end
    else begin : lsm assign tx_level[5*g +: 5] = {{(4-`MOIRAI_FIFO_AW){1'b0}}, lvl[g]}; end
  end endgenerate

  reg [5:0] sticky;
  always @(posedge clk or negedge rst)
    if (!rst)           sticky <= 6'd0;
    else if (clr_flags) sticky <= 6'd0;
    else                sticky <= sticky | {ev_late, ev_spin, sig};

  moirai_host #(.FIFO_AW(`MOIRAI_FIFO_AW)) host (
      .clk(clk), .rst_n(rst), .sck(s2[13]), .csn(s2[15]), .mosi(s2[14]), .miso(miso),
      .kill_all(kill_all), .clr_flags(clr_flags), .cfg_lat(cfg_lat), .cfg_od(cfg_od),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .mw_req(mw_req), .mw_addr(mw_addr), .mw_data(mw_data), .mw_ack(mw_go),
      .tx_push(tx_push), .tx_din(tx_din), .tx_level(tx_level),
      .cfg_maska(cfg_maska), .cfg_maskb(cfg_maskb), .cfg_wrap(cfg_wrap), .cfg_det(cfg_det),
      .cfg_mark(cfg_mark), .cfg_split(cfg_split), .cfg_post(cfg_post),
      .h_reset(h_reset), .h_arm(h_arm), .h_freeze(h_freeze), .h_rp_set(h_rp_set),
      .h_addr_set(h_addr_set), .h_next(h_next), .h_ptr(h_ptr), .h_wr(h_wr), .h_wr_ack(h_wr_ack),
      .h_q(h_q), .wp(wp), .rp(rp), .tstat({frozen, trig, dropped, ovf}),
      .flags({sticky[5:4], ovf, |active, sticky[3:0]}), .active(active), .max_lag(max_lag));

  assign uio_out = pin_o[7:0];
  assign uio_oe  = pin_oe[7:0];
  // uo[6]: the trace has something to read, or a flag is up
  assign uo_out  = {miso, (wp != rp) | (|sticky) | ovf, pin_o[13:8] & pin_oe[13:8]};

  wire _unused = &{1'b0, ena, tx_full, pin_o[15:14], pin_oe[15:14]};
endmodule
