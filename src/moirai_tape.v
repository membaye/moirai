/*
 * Moirai trace and data memory.
 * SPDX-License-Identifier: Apache-2.0
 *
 * One SRAM, three uses:
 *
 *  - A ring of 32-bit records, {kind[3:0], time[11:0], data[15:0]}, from four
 *    sources: edges on the pins the threads can read (kind 0), changes in what
 *    the chip drives (1), thread starts and marks (3), and whatever threads
 *    push (4..15).  Thread records carry the thread's *logical* time, so the
 *    stamp is when the thing happened, not when it was written down.  A kind-2
 *    record holds the upper 28 bits of time for the records that follow it.
 *  - 16-bit data memory for threads (seek, tget, tput), through a one-word
 *    cache so that a hit costs no time.
 *  - Plain word access for the host.
 *
 * The ring is words [split, top].  With `wrap` it overwrites its oldest record
 * and runs until a thread or the host freezes it, which keeps what led up to
 * the trigger.  Without it, the ring stops taking records when full.
 */
`default_nettype none

module moirai_tape #(
    parameter AW = 9
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire [15:0]   now,
    // sources
    input  wire [15:0]   pin_i,        // what threads read
    input  wire [15:0]   drv,          // what the chip drives
    input  wire          rec_v,
    input  wire [3:0]    rec_kind,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [15:0]   rec_t,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [15:0]   rec_data,
    output wire          rec_free,
    input  wire          spawn_ack,
    input  wire [8:0]    spawn_pc,
    input  wire [1:0]    spawn_frame,
    input  wire          t_arm,
    // thread data memory
    input  wire [AW:0]   dm_addr,
    output wire          dm_hit,
    output wire [15:0]   dm_q,
    input  wire          dm_pf,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire [AW:0]   dm_pf_addr,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire          dm_put,
    input  wire [15:0]   dm_d,
    output wire          dm_put_free,
    // host
    input  wire [15:0]   cfg_maska,
    input  wire [15:0]   cfg_maskb,
    input  wire          cfg_wrap,
    input  wire [AW-1:0] cfg_split,
    input  wire [AW-1:0] cfg_post,
    input  wire          h_reset,
    input  wire          h_arm,
    input  wire          h_freeze,
    input  wire          h_rp_set,
    input  wire          h_addr_set,
    input  wire [AW-1:0] h_ptr,
    input  wire          h_wr,         // held until h_wr_ack
    input  wire [31:0]   h_wdata,
    output reg           h_wr_ack,
    input  wire          h_next,       // the word at the host address was taken
    output wire [31:0]   h_q,
    output reg  [AW-1:0] wp,
    output reg  [AW-1:0] rp,
    output reg           frozen,
    output reg           trig,
    output reg           ovf,          // a record found the ring full
    output reg           dropped,      // an edge came before the last was written
    input  wire          clr,
    // SRAM
    output wire          mem_en,
    output wire          mem_we,
    output wire [AW-1:0] mem_addr,
    output wire [31:0]   mem_d,
    output wire [31:0]   mem_bm,
    input  wire [31:0]   mem_q
);
  localparam [AW-1:0] TOP = {AW{1'b1}};

  // {ep_hi, now} is a 40-bit clock; its upper 28 bits are the epoch
  reg  [23:0] ep_hi;
  wire [27:0] ep = {ep_hi, now[15:12]};

  // ---------------------------------------------------------------- sources
  // One pending record per source: {epoch lsb, time[11:0], data[15:0]}
  reg  [15:0] a0, a1, b0;
  reg         pa_v, pb_v, ps_v, pt_v, snap;
  reg  [28:0] pa_r, pb_r, ps_r;
  reg  [32:0] pt_r;
  wire        a_chg = |((a0 ^ a1) & cfg_maska) | (snap & |cfg_maska);
  wire        b_chg = |((drv ^ b0) & cfg_maskb) | (snap & |cfg_maskb);
  // A change in what the chip drives is stamped with the time at which a
  // thread would see it if the pin were wired straight back in.
  wire [12:0] tb = now[12:0] + 13'd3;

  assign rec_free = ~pt_v;

  // ----------------------------------------------------------------- writer
  wire [32:0] cur = pa_v ? {pa_r[28], 4'd0, pa_r[27:0]} :
                    pb_v ? {pb_r[28], 4'd1, pb_r[27:0]} :
                    ps_v ? {ps_r[28], 4'd3, ps_r[27:0]} : pt_r;
  wire        any    = pa_v | pb_v | ps_v | pt_v;
  // A record is within half an epoch of now, before or (for a drive record) after.
  wire [27:0] cur_ep = (ep[0] == cur[32]) ? ep : cur[27] ? ep - 28'd1 : ep + 28'd1;
  reg  [27:0] last_ep;
  reg         ep_ok;
  reg  [4:0]  anchor;
  reg  [AW-1:0] post;
  wire        is_mark = (cur[31:28] == 4'd3) & (cur[15:13] == 3'd2);   // a thread's freeze
  wire        need_ep = ~ep_ok | (last_ep != cur_ep);
  wire [AW-1:0] wp_n = (wp == TOP) ? cfg_split : wp + 1'b1;
  wire [AW-1:0] rp_n = (rp == TOP) ? cfg_split : rp + 1'b1;
  wire        full   = (wp_n == rp);
  wire        w_go   = any & ~frozen;
  wire        w_drop = w_go & full & ~cfg_wrap;
  wire        rec_wr = w_go & ~w_drop;                // a record or an epoch goes to memory
  wire        w_data = rec_wr & ~need_ep;             // the pending record itself
  wire        leave  = w_drop | w_data;               // the chosen record goes, written or not
  wire        leave_a = leave & pa_v;
  wire        leave_b = leave & ~pa_v & pb_v;
  wire        leave_s = leave & ~pa_v & ~pb_v & ps_v;
  wire        leave_t = leave & ~pa_v & ~pb_v & ~ps_v;

  // ----------------------------------------------------- thread data memory
  reg           head_v, want_v, rd_head, put_v;
  reg  [AW-1:0] head_a, want_a, rd_a;
  reg  [31:0]   head_d;
  reg  [AW:0]   put_a;
  reg  [15:0]   put_d;
  assign dm_hit      = head_v & (head_a == dm_addr[AW:1]);
  assign dm_q        = dm_addr[0] ? head_d[31:16] : head_d[15:0];
  assign dm_put_free = ~put_v;
  wire need_fetch = want_v & ~(head_v & head_a == want_a) & ~rd_head;

  // ------------------------------------------------------------------- host
  reg  [AW-1:0] h_addr;
  reg  [31:0]   hq;
  reg           hq_v, rd_host;
  wire [AW-1:0] h_inc = (h_addr == TOP) ? cfg_split : h_addr + 1'b1;
  wire          hw_v  = h_wr & ~h_wr_ack;
  assign h_q = hq;

  // ------------------------------------------------- one SRAM access a cycle
  wire put_wr = ~rec_wr & put_v;
  wire hd_rd  = ~rec_wr & ~put_wr & need_fetch;
  wire hw_wr  = ~rec_wr & ~put_wr & ~hd_rd & hw_v;
  wire hq_rd  = ~rec_wr & ~put_wr & ~hd_rd & ~hw_wr & ~hq_v & ~rd_host;

  assign mem_we   = rec_wr | put_wr | hw_wr;
  assign mem_en   = mem_we | hd_rd | hq_rd;
  assign mem_addr = rec_wr ? wp : put_wr ? put_a[AW:1] : hd_rd ? want_a : h_addr;
  assign mem_d    = rec_wr ? (need_ep ? {4'd2, cur_ep} : cur[31:0]) :
                    put_wr ? {put_d, put_d} : h_wdata;
  assign mem_bm   = put_wr ? (put_a[0] ? 32'hFFFF0000 : 32'h0000FFFF) : 32'hFFFFFFFF;

  // head cache, patched by a store to the word it holds
  wire          pv    = put_v | dm_put;
  wire [AW:0]   paddr = put_v ? put_a : dm_addr;
  wire [15:0]   pdata = put_v ? put_d : dm_d;
  wire [AW-1:0] ha    = rd_head ? rd_a : head_a;
  wire [31:0]   hbase = rd_head ? mem_q : head_d;
  wire          hpat  = pv & (paddr[AW:1] == ha);

  wire arm = h_arm | t_arm | h_reset;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ep_hi <= 24'd0;
      a0 <= 16'd0; a1 <= 16'd0; b0 <= 16'd0;
      pa_v <= 1'b0; pb_v <= 1'b0; ps_v <= 1'b0; pt_v <= 1'b0; snap <= 1'b0;
      pa_r <= 29'd0; pb_r <= 29'd0; ps_r <= 29'd0; pt_r <= 33'd0;
      last_ep <= 28'd0; ep_ok <= 1'b0; anchor <= 5'd0; post <= {AW{1'b0}};
      wp <= {AW{1'b0}}; rp <= {AW{1'b0}};
      frozen <= 1'b0; trig <= 1'b0; ovf <= 1'b0; dropped <= 1'b0;
      head_v <= 1'b0; want_v <= 1'b0; rd_head <= 1'b0; put_v <= 1'b0;
      head_a <= {AW{1'b0}}; want_a <= {AW{1'b0}}; rd_a <= {AW{1'b0}};
      head_d <= 32'd0; put_a <= {(AW+1){1'b0}}; put_d <= 16'd0;
      h_addr <= {AW{1'b0}}; hq <= 32'd0; hq_v <= 1'b0; rd_host <= 1'b0; h_wr_ack <= 1'b0;
    end else begin
      if (now == 16'hffff) ep_hi <= ep_hi + 24'd1;
      if (clr) begin ovf <= 1'b0; dropped <= 1'b0; end

      // ---- sources
      a0 <= pin_i; a1 <= a0; b0 <= drv;
      snap <= 1'b0;
      if (a_chg) begin
        if (pa_v & ~leave_a & ~frozen) dropped <= 1'b1;
        pa_v <= 1'b1; pa_r <= {now[12:0], a0};
      end
      if (b_chg) begin
        if (pb_v & ~leave_b & ~frozen) dropped <= 1'b1;
        pb_v <= 1'b1; pb_r <= {tb, drv};
      end
      if (spawn_ack) begin
        if (ps_v & ~leave_s & ~frozen) dropped <= 1'b1;
        ps_v <= 1'b1; ps_r <= {now[12:0], 3'd1, 2'd0, spawn_frame, spawn_pc};
      end
      if (rec_v) begin
        pt_v <= 1'b1; pt_r <= {rec_t[12], rec_kind, rec_t[11:0], rec_data};
      end

      // ---- writer
      if (w_drop) ovf <= 1'b1;
      if (rec_wr) begin
        wp <= wp_n;
        if (full) rp <= rp_n;
        if (need_ep) begin
          last_ep <= cur_ep; ep_ok <= 1'b1; anchor <= 5'd0;
        end else begin
          anchor <= anchor + 5'd1;
          if (anchor == 5'd31) ep_ok <= 1'b0;      // a fresh anchor every 32 records
          // a thread's freeze mark starts the count; the ring stops cfg_post records after it
          if (trig) begin
            post <= post - 1'b1;
            if (post == {{(AW-1){1'b0}}, 1'b1}) frozen <= 1'b1;
          end else if (is_mark) begin
            trig <= 1'b1; post <= cfg_post;
            if (cfg_post == {AW{1'b0}}) frozen <= 1'b1;
          end
        end
      end
      if (leave_a & ~a_chg)     pa_v <= 1'b0;
      if (leave_b & ~b_chg)     pb_v <= 1'b0;
      if (leave_s & ~spawn_ack) ps_v <= 1'b0;
      if (leave_t & ~rec_v)     pt_v <= 1'b0;
      // a frozen ring takes nothing, and nobody waits for it
      if (frozen) begin
        pa_v <= 1'b0; pb_v <= 1'b0; ps_v <= 1'b0; pt_v <= 1'b0;
      end

      if (h_freeze) frozen <= 1'b1;
      if (arm) begin
        frozen <= 1'b0; trig <= 1'b0; ep_ok <= 1'b0; snap <= 1'b1;
      end
      if (h_rp_set) rp <= h_ptr;
      if (h_reset) begin
        wp <= cfg_split; rp <= cfg_split; ovf <= 1'b0; dropped <= 1'b0;
        pa_v <= 1'b0; pb_v <= 1'b0; ps_v <= 1'b0; pt_v <= 1'b0;
      end

      // ---- thread data memory
      rd_head <= hd_rd;
      if (hd_rd) rd_a <= want_a;
      if (dm_pf) begin want_a <= dm_pf_addr[AW:1]; want_v <= 1'b1; end
      if (rd_head) begin head_a <= rd_a; head_v <= 1'b1; end
      head_d <= hbase;
      if (hpat) begin
        if (paddr[0]) head_d[31:16] <= pdata; else head_d[15:0] <= pdata;
      end
      if (hw_wr & (h_addr == ha)) head_v <= 1'b0;     // the host changed that word
      if (rec_wr & (wp == ha))    head_v <= 1'b0;     // or a record landed on it
      if (dm_put) begin put_v <= 1'b1; put_a <= dm_addr; put_d <= dm_d; end
      else if (put_wr) put_v <= 1'b0;

      // ---- host
      h_wr_ack <= hw_wr;
      rd_host  <= hq_rd & ~h_next & ~h_addr_set;     // not if the address moves under it
      if (rd_host) begin hq <= mem_q; hq_v <= 1'b1; end
      // the host's copy goes stale when the word behind it is written
      if ((rec_wr & (wp == h_addr)) | (put_wr & (put_a[AW:1] == h_addr))) hq_v <= 1'b0;
      if (hw_wr | h_next) begin h_addr <= h_inc; hq_v <= 1'b0; end
      if (h_addr_set)     begin h_addr <= h_ptr; hq_v <= 1'b0; end
    end
  end
endmodule
