/*
 * Moirai: the kernel with its trace and data memory.  The two SRAMs and the
 * host port sit outside, so the same block runs in the chip and in the
 * lockstep simulation.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none
// Build-time size, so a layout run can trade threads for area: -DMOIRAI_NT=12
`ifndef MOIRAI_NT
`define MOIRAI_NT 16
`endif
module moirai_sys (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [15:0] pin_i,
    output wire [15:0] pin_o,
    output wire [15:0] pin_oe,
    input  wire [15:0] cfg_od,
    input  wire [4:0]  cfg_lat,
    input  wire        spawn_req,
    input  wire [8:0]  spawn_pc,
    input  wire [1:0]  spawn_frame,
    output wire        spawn_ack,
    input  wire        kill_all,
    input  wire        clr_stat,
    input  wire [3:0]  tx_ne,
    input  wire [31:0] tx_data,
    output wire [3:0]  tx_pop,
    // program memory
    output wire        imem_en,
    output wire [8:0]  imem_addr,
    input  wire [31:0] imem_q,
    // trace and data memory
    output wire        dmem_en,
    output wire        dmem_we,
    output wire [8:0]  dmem_addr,
    output wire [31:0] dmem_d,
    output wire [31:0] dmem_bm,
    input  wire [31:0] dmem_q,
    // host side of the trace
    input  wire [15:0] cfg_maska,
    input  wire [15:0] cfg_maskb,
    input  wire        cfg_wrap,
    input  wire        cfg_det,
    input  wire        cfg_mark,
    input  wire [8:0]  cfg_split,
    input  wire [8:0]  cfg_post,
    input  wire        h_reset,
    input  wire        h_arm,
    input  wire        h_freeze,
    input  wire        h_rp_set,
    input  wire        h_addr_set,
    input  wire [8:0]  h_ptr,
    input  wire        h_wr,
    input  wire [31:0] h_wdata,
    output wire        h_wr_ack,
    input  wire        h_next,
    output wire [31:0] h_q,
    output wire [8:0]  wp,
    output wire [8:0]  rp,
    output wire        frozen,
    output wire        trig,
    output wire        ovf,
    output wire        dropped,
    // status
    output wire        ev_late,
    output wire        ev_spin,
    output wire [3:0]  sig,
    output wire [15:0] active,
    output wire [4:0]  max_lag
);
  wire [15:0] now, rec_t, rec_data, dm_q, dm_d;
  wire [3:0]  rec_kind, wires;
  wire [9:0]  dm_addr, dm_pf_addr;
  wire        rec_v, rec_free, tape_arm, dm_hit, dm_pf, dm_put, dm_put_free;

  wire [`MOIRAI_NT-1:0] act;
  genvar gi;
  generate for (gi = 0; gi < 16; gi = gi + 1) begin : ga
    if (gi < `MOIRAI_NT) begin : on  assign active[gi] = act[gi]; end
    else                 begin : off assign active[gi] = 1'b0;    end
  end endgenerate

  moirai_core #(.MW(10), .NT(`MOIRAI_NT)) core (
      .clk(clk), .rst_n(rst_n), .pin_i(pin_i), .pin_o(pin_o), .pin_oe(pin_oe), .wires(wires),
      .cfg_od(cfg_od), .cfg_lat(cfg_lat),
      .imem_en(imem_en), .imem_addr(imem_addr), .imem_q(imem_q),
      .spawn_req(spawn_req), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame), .spawn_ack(spawn_ack),
      .kill_all(kill_all),
      .tx_ne(tx_ne), .tx_data(tx_data), .tx_pop(tx_pop),
      .rec_v(rec_v), .rec_kind(rec_kind), .rec_t(rec_t), .rec_data(rec_data), .rec_free(rec_free),
      .cfg_det(cfg_det), .cfg_mark(cfg_mark), .tape_arm(tape_arm),
      .dm_addr(dm_addr), .dm_hit(dm_hit), .dm_q(dm_q), .dm_pf(dm_pf), .dm_pf_addr(dm_pf_addr),
      .dm_put(dm_put), .dm_d(dm_d), .dm_put_free(dm_put_free),
      .ev_late(ev_late), .ev_spin(ev_spin), .sig(sig), .active(act),
      .max_lag(max_lag), .clr_stat(clr_stat), .now(now));

  // What the chip drives: two internal wires, uo[5:0], and the uio enables.
  wire [15:0] drv = {wires[1:0], pin_o[13:8] & pin_oe[13:8], pin_oe[7:0]};

  moirai_tape #(.AW(9)) tape (
      .clk(clk), .rst_n(rst_n), .now(now), .pin_i(pin_i), .drv(drv),
      .rec_v(rec_v), .rec_kind(rec_kind), .rec_t(rec_t), .rec_data(rec_data), .rec_free(rec_free),
      .spawn_ack(spawn_ack), .spawn_pc(spawn_pc), .spawn_frame(spawn_frame),
      .t_arm(tape_arm),
      .dm_addr(dm_addr), .dm_hit(dm_hit), .dm_q(dm_q), .dm_pf(dm_pf), .dm_pf_addr(dm_pf_addr),
      .dm_put(dm_put), .dm_d(dm_d), .dm_put_free(dm_put_free),
      .cfg_maska(cfg_maska), .cfg_maskb(cfg_maskb), .cfg_wrap(cfg_wrap),
      .cfg_split(cfg_split), .cfg_post(cfg_post),
      .h_reset(h_reset), .h_arm(h_arm), .h_freeze(h_freeze), .h_rp_set(h_rp_set),
      .h_addr_set(h_addr_set), .h_ptr(h_ptr), .h_wr(h_wr), .h_wdata(h_wdata), .h_wr_ack(h_wr_ack),
      .h_next(h_next), .h_q(h_q), .wp(wp), .rp(rp), .frozen(frozen), .trig(trig),
      .ovf(ovf), .dropped(dropped), .clr(clr_stat),
      .mem_en(dmem_en), .mem_we(dmem_we), .mem_addr(dmem_addr), .mem_d(dmem_d), .mem_bm(dmem_bm),
      .mem_q(dmem_q));

  wire _unused = &{1'b0, wires[3:2], pin_o[15:14], pin_oe[15:14]};
endmodule
