/* SPDX-License-Identifier: Apache-2.0 */
`default_nettype none
// Simulation top for the lockstep runs: the kernel block and its two memories.
module sys_top (
    input  wire        clk, rst_n,
    input  wire [15:0] pin_i,
    output wire [15:0] pin_o, pin_oe,
    input  wire [15:0] cfg_od,
    input  wire [4:0]  cfg_lat,
    input  wire        spawn_req,
    input  wire [8:0]  spawn_pc,
    input  wire [1:0]  spawn_frame,
    output wire        spawn_ack,
    input  wire [3:0]  tx_ne,
    input  wire [31:0] tx_data,
    output wire [3:0]  tx_pop,
    input  wire [15:0] cfg_maska, cfg_maskb,
    input  wire        cfg_wrap, cfg_det, cfg_mark,
    input  wire [8:0]  cfg_split, cfg_post,
    input  wire        h_reset, h_arm, h_freeze, h_addr_set, h_next,
    input  wire [8:0]  h_ptr,
    output wire [31:0] h_q,
    output wire [8:0]  wp, rp,
    output wire        frozen, trig, ovf, dropped, ev_late, ev_spin,
    output wire [3:0]  sig,
    output wire [15:0] active,
    output wire [4:0]  max_lag
);
  wire        imem_en, dmem_en, dmem_we, h_wr_ack;
  wire [8:0]  imem_addr, dmem_addr;
  wire [31:0] imem_q, dmem_q, dmem_d, dmem_bm;
  moirai_sys sys (
      .clk(clk), .rst_n(rst_n), .pin_i(pin_i), .pin_o(pin_o), .pin_oe(pin_oe),
      .cfg_od(cfg_od), .cfg_lat(cfg_lat),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .kill_all(1'b0), .clr_stat(1'b0),
      .tx_ne(tx_ne), .tx_data(tx_data), .tx_pop(tx_pop),
      .imem_en(imem_en), .imem_addr(imem_addr), .imem_q(imem_q),
      .dmem_en(dmem_en), .dmem_we(dmem_we), .dmem_addr(dmem_addr), .dmem_d(dmem_d), .dmem_bm(dmem_bm),
      .dmem_q(dmem_q),
      .cfg_maska(cfg_maska), .cfg_maskb(cfg_maskb), .cfg_wrap(cfg_wrap), .cfg_det(cfg_det),
      .cfg_mark(cfg_mark), .cfg_split(cfg_split), .cfg_post(cfg_post),
      .h_reset(h_reset), .h_arm(h_arm), .h_freeze(h_freeze), .h_rp_set(1'b0),
      .h_addr_set(h_addr_set), .h_ptr(h_ptr), .h_wr(1'b0), .h_wdata(32'd0), .h_wr_ack(h_wr_ack),
      .h_next(h_next), .h_q(h_q), .wp(wp), .rp(rp), .frozen(frozen), .trig(trig),
      .ovf(ovf), .dropped(dropped),
      .ev_late(ev_late), .ev_spin(ev_spin), .sig(sig), .active(active), .max_lag(max_lag));
  moirai_ram imem (.clk(clk), .en(imem_en), .we(1'b0), .addr(imem_addr), .din(32'd0), .bm(32'd0), .q(imem_q));
  moirai_ram dmem (.clk(clk), .en(dmem_en), .we(dmem_we), .addr(dmem_addr), .din(dmem_d), .bm(dmem_bm), .q(dmem_q));
  wire _unused = &{1'b0, h_wr_ack};
endmodule
