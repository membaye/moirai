/*
 * Moirai: a discrete-event kernel in silicon.
 * SPDX-License-Identifier: Apache-2.0
 *
 * Threads run at *logical* time t, always slightly in the past of the physical
 * cycle counter `now`.  Inputs are read from a short history (the past is
 * addressable) and outputs are written into a short schedule (the future is
 * writable).  As long as a thread runs within LAT cycles of its logical time,
 * pin timing does not depend on when, or in what order, threads were issued.
 *
 * Order rule: ready threads run in order of (t, thread id), each until it
 * advances time.  Anything with logical time t is selectable from cycle t+1.
 *
 * Pipeline: F pick a thread or predict the next pc, address the SRAM
 *           D instruction on the SRAM output; peek at it to steer F
 *           X everything else, from registers
 * A first instruction runs at lag 3.  X squashes younger work when a prediction
 * was wrong or when what it did could change who should run next.
 */
`default_nettype none

module moirai_core #(
    parameter NT  = 16,   // threads
    parameter TW  = 4,    // log2(NT)
    parameter HD  = 17,   // input history: 16 samples and one to see an edge
    parameter FD  = 16,   // output schedule depth (power of two)
    parameter FW  = 4     // log2(FD)
) (
    input  wire        clk,
    input  wire        rst_n,
    // synchronised pins: [7:0] uio, [15:8] ui.  Pins 16..23 are internal wires.
    input  wire [15:0] pin_i,
    output reg  [15:0] pin_o,
    output reg  [15:0] pin_oe,
    input  wire [15:0] cfg_od,      // open drain: a driven 1 becomes a release
    input  wire [4:0]  cfg_lat,     // logical-to-pin latency
    // program memory (synchronous read, data valid the cycle after imem_en)
    output wire        imem_en,
    output wire [8:0]  imem_addr,
    input  wire [31:0] imem_q,
    // host thread start
    input  wire        spawn_req,
    input  wire [8:0]  spawn_pc,
    input  wire [1:0]  spawn_frame,
    output wire        spawn_ack,
    input  wire        kill_all,
    // FIFOs, four channels
    input  wire [3:0]  tx_ne,
    input  wire [31:0] tx_data,
    output wire [3:0]  tx_pop,
    input  wire [3:0]  rx_full,
    output wire [3:0]  rx_push,
    output wire [7:0]  rx_data,
    // status
    output reg         ev_late,     // an effect missed its slot
    output reg         ev_spin,     // SPIN with no free thread
    output reg         ev_ovf,      // PUSH into a full FIFO
    output reg  [3:0]  sig,         // SIG pulses
    output wire [NT-1:0] active,
    output reg  [15:0] now
);
  integer i, j;
  genvar g;

  localparam S_FREE = 3'd0, S_READY = 3'd1, S_TIMER = 3'd2,
             S_PIN  = 3'd3, S_POP   = 3'd4, S_JOIN  = 3'd5;

  localparam O_PIN = 4'd0,  O_OUT = 4'd1,  O_IN  = 4'd2,  O_BR   = 4'd3,
             O_ALU = 4'd4,  O_LDI = 4'd5,  O_SPIN = 4'd6, O_CUT  = 4'd7,
             O_FIFO = 4'd8, O_SETN = 4'd9, O_SYS = 4'd10, O_OUTC = 4'd11,
             O_INC = 4'd12, O_OUTS = 4'd13, O_SIG = 4'd14, O_NOP = 4'd15;

  localparam A_IMM = 3'd0, A_REG = 3'd1, A_POS = 3'd2, A_NEG = 3'd3,
             A_ANY = 3'd4, A_HI  = 3'd5, A_LO  = 3'd6, A_SYS = 3'd7;

  // ------------------------------------------------------------------ state
  reg [2:0]    st   [0:NT-1];
  reg [8:0]    pc   [0:NT-1];
  reg [15:0]   tm   [0:NT-1];
  reg [4:0]    cnt  [0:NT-1];
  reg          tf   [0:NT-1];
  reg [1:0]    fr   [0:NT-1];
  reg [NT-1:0] anc  [0:NT-1];
  reg [TW-1:0] par  [0:NT-1];
  reg [2:0]    wm   [0:NT-1];   // wait mode, same coding as A_*
  reg [4:0]    wp   [0:NT-1];   // wait pin, or FIFO channel

  reg [15:0]   rf   [0:31];
  reg [31:0]   crc  [0:3];
  reg [31:0]   poly [0:3];
  reg [2:0]    run  [0:3];
  reg          lastb[0:3];
  reg          line [0:3];
  reg [4:0]    pinx [0:3];

  // stage D: the SRAM output belongs to this thread and pc
  reg          dv, dnew;
  reg [TW-1:0] dth;
  reg [8:0]    dpc;

  // stage X: instruction and working copy of its thread
  reg [31:0]   ir;
  reg          xv;
  reg [TW-1:0] xth;
  reg [8:0]    xpc;
  reg [15:0]   xt;
  reg [4:0]    xn;
  reg          xT;
  reg [1:0]    xf;

  // ----------------------------------------------------- the past: inputs
  reg  [31:0] hist [0:HD-1];
  wire [31:0] pins_now;
  wire [3:0]  vwire;
  assign pins_now = {8'h00, vwire, vwire, pin_i};

  // --------------------------------------------------- the future: outputs
  // Three sets per slot; 0 beats 1 beats release, so order never matters.
  reg [23:0] f0 [0:FD-1];
  reg [23:0] f1 [0:FD-1];
  reg [23:0] fz [0:FD-1];
  reg [7:0]  vlow;                       // the two ends of four internal wires
  assign vwire = ~(vlow[3:0] | vlow[7:4]);

  // ---------------------------------------------------------------- decode
  wire [3:0]  op  = ir[31:28];
  wire [2:0]  am  = (op == O_LDI) ? A_IMM : ir[27:25];
  wire [6:0]  aa  = (op == O_LDI) ? 7'd0  : ir[24:18];
  wire        is_out = (op == O_OUT) | (op == O_OUTC) | (op == O_OUTS);
  wire        is_in  = (op == O_IN)  | (op == O_INC);
  wire        is_io  = is_out | is_in;
  wire [1:0]  lb  = (is_io | op == O_PIN) ? ir[17:16] : 2'd0;

  function [4:0] rmap(input [1:0] f, input [3:0] r);
    rmap = r[3] ? {2'b00, r[2:0]} : {f, r[2:0]};
  endfunction

  // register read ports: a = the operand a field modifies, b = source, d = delay
  wire [3:0] ra_f = is_io ? ir[10:7] : (op == O_BR) ? ir[12:9] :
                    (op == O_FIFO) ? ir[15:12] : ir[13:10];
  wire [4:0] ra = rmap(xf, ra_f);
  wire [4:0] rb = rmap(xf, (am == A_REG) ? aa[3:0] : ir[3:0]);
  wire [15:0] va = rf[ra];
  wire [15:0] vb = rf[rb];

  wire [15:0] lag16 = now - xt;
  wire [4:0]  lag   = (|lag16[15:5]) ? 5'd31 : lag16[4:0];
  wire        late  = (lag >= cfg_lat);
  wire [FW-1:0] slot = late ? now[FW-1:0] + 1'b1 : xt[FW-1:0] + cfg_lat[FW-1:0];

  // ------------------------------------------------------------- pin access
  wire [4:0] pa = (is_io ? ir[15:11] : (op == O_BR) ? ir[13:9] : ir[4:0]) ^ pinx[xf];
  wire [4:0] pb = (is_io ? ir[15:11] ^ 5'd1 : ir[11:7]) ^ pinx[xf];
  wire [3:0] hidx = (lag > 5'd15) ? 4'd15 : lag[3:0];
  wire [31:0] snap = hist[hidx];           // every pin, as it was at time t
  wire s_a = snap[pa];
  wire s_b = snap[pb];

  wire        cb    = crc[xf][31];
  wire        o_raw = (op == O_OUTC) ? cb : (op == O_OUTS) ? ~lastb[xf]
                                          : (ir[6] ? va[15] : va[0]);
  wire        o_bit = o_raw ^ ir[5];
  wire        o_lvl = ir[2] ? (line[xf] ^ ~o_bit) : o_bit;
  wire        i_bit = (ir[2] ? ~(s_a ^ line[xf]) : s_a) ^ ir[5];
  wire        m_bit = is_in ? i_bit : o_bit;          // bit seen by the run monitor

  reg  [23:0] w0, w1, wz;
  always @* begin
    w0 = 24'd0; w1 = 24'd0; wz = 24'd0;
    if (xv && op == O_PIN) begin
      for (i = 0; i < 24; i = i + 1) begin
        if (pa == i[4:0]) begin
          if (ir[6:5] == 2'd0) w0[i] = 1'b1;
          if (ir[6:5] == 2'd1) w1[i] = 1'b1;
          if (ir[6:5] == 2'd2) wz[i] = 1'b1;
        end
        if (pb == i[4:0]) begin
          if (ir[13:12] == 2'd0) w0[i] = 1'b1;
          if (ir[13:12] == 2'd1) w1[i] = 1'b1;
          if (ir[13:12] == 2'd2) wz[i] = 1'b1;
        end
      end
    end else if (xv && is_out) begin
      for (i = 0; i < 24; i = i + 1) begin
        if (pa == i[4:0])          begin w0[i] = ~o_lvl; w1[i] = o_lvl;  end
        if (ir[3] && pb == i[4:0]) begin w0[i] = o_lvl;  w1[i] = ~o_lvl; end
      end
    end
  end

  // --------------------------------------------------------------- branches
  wire [3:0] cond  = ir[17:14];
  wire       vaz   = (va == 16'd0);
  wire [1:0] ch    = ir[11:10] ^ xf;
  wire       rhit  = (run[xf] == ir[11:9]) & (~ir[12] | lastb[xf]);
  reg        taken;
  always @* begin
    case (cond)
      4'd0:  taken = 1'b1;
      4'd1:  taken = vaz;
      4'd2:  taken = ~vaz;
      4'd3:  taken = va[0];
      4'd4:  taken = (va != 16'd1);           // decrement, loop until zero
      4'd5:  taken = s_a;
      4'd6:  taken = ~s_a;
      4'd7:  taken = xT;
      4'd8:  taken = ~xT;
      4'd9:  taken = rhit;
      4'd10: taken = ~rhit;
      4'd11: taken = va[15];
      4'd12: taken = ~tx_ne[ir[10:9] ^ xf];
      4'd13: taken = 1'b1;                    // CALL: ra <= pc+1
      4'd14: taken = 1'b1;                    // JR ra
      default: taken = lastb[xf];
    endcase
  end

  wire       looping = (lb != 2'd0) & (xn != 5'd0);
  wire [8:0] back    = (lb == 2'd1) ? 9'd0 : (lb == 2'd2) ? 9'd1 : 9'd3;
  wire [8:0] pcp1    = xpc + 9'd1;
  wire       br_t    = (op == O_BR) & taken;
  wire       cut_j   = (op == O_CUT) & ir[9];
  wire [8:0] npc     = looping ? xpc - back :
                       (br_t & cond == 4'd14) ? va[8:0] :
                       (br_t | cut_j) ? ir[8:0] : pcp1;

  // ------------------------------------------------------------------ FIFOs
  wire is_pop   = (op == O_FIFO) & ~ir[17];
  wire is_push  = (op == O_FIFO) &  ir[17];
  wire pop_ok   = tx_ne[ch];
  wire pop_wait = is_pop & ~pop_ok & ~ir[8];
  wire [7:0] txd = tx_data[8*ch +: 8];
  assign tx_pop  = (xv & is_pop & pop_ok) ? (4'd1 << ch) : 4'd0;
  assign rx_push = (xv & is_push & ~rx_full[ch]) ? (4'd1 << ch) : 4'd0;
  assign rx_data = ir[16] ? va[15:8] : va[7:0];

  // ---------------------------------------------------------- time advance
  wire [15:0] dreg = (aa[5:4] == 2'd0) ? vb : (aa[5:4] == 2'd1) ? {1'b0, vb[15:1]} :
                     (aa[5:4] == 2'd2) ? {2'b0, vb[15:2]} : vb + {1'b0, vb[15:1]};
  wire [15:0] dly  = (am == A_REG) ? dreg : {9'd0, aa};
  wire        is_t = (am == A_IMM) | (am == A_REG);
  wire        is_w = (am != A_IMM) & (am != A_REG) & (am != A_SYS);
  wire        cont = xv & ~pop_wait & (am == A_IMM) & (aa == 7'd0);
  wire        ended = xv & ~pop_wait & (am == A_SYS) & ~aa[0];
  wire        joins = xv & ~pop_wait & (am == A_SYS) &  aa[0];

  // Look back through the history: did the awaited event already happen?
  wire [4:0] wpin = aa[4:0] ^ pinx[xf];
  reg        hfound;
  reg [3:0]  hk;
  reg        hc, hpv;
  always @* begin
    hfound = 1'b0; hk = 4'd0;
    hc = 1'b0; hpv = 1'b0;
    for (j = 0; j < HD-1; j = j + 1) begin          // later j = earlier in time
      hc  = hist[j][wpin];
      hpv = hist[j+1][wpin];
      case (am)
        A_POS: if (j[4:0] < lag  &&  hc && !hpv) begin hfound = 1'b1; hk = j[3:0]; end
        A_NEG: if (j[4:0] < lag  && !hc &&  hpv) begin hfound = 1'b1; hk = j[3:0]; end
        A_ANY: if (j[4:0] < lag  &&  hc != hpv)  begin hfound = 1'b1; hk = j[3:0]; end
        A_HI:  if (j[4:0] <= lag &&  hc)         begin hfound = 1'b1; hk = j[3:0]; end
        A_LO:  if (j[4:0] <= lag && !hc)         begin hfound = 1'b1; hk = j[3:0]; end
        default: ;
      endcase
    end
  end

  // Families
  reg [NT-1:0] desc, pdesc, freev, isjoin;
  always @* for (i = 0; i < NT; i = i + 1) begin
    desc[i]   = (st[i] != S_FREE) & anc[i][xth];
    pdesc[i]  = (st[i] != S_FREE) & anc[i][par[xth]];
    freev[i]  = (st[i] == S_FREE);
    isjoin[i] = (st[i] == S_JOIN);
  end
  assign active = ~freev;
  wire [NT-1:0] me      = {{(NT-1){1'b0}}, 1'b1} << xth;
  wire          has_par = anc[xth][par[xth]];
  wire          usurp   = xv & (op == O_CUT) & ir[16] & has_par;
  wire [NT-1:0] victims = ~(xv & op == O_CUT) ? {NT{1'b0}} : ~ir[16] ? desc :
                          has_par ? (pdesc | ({{(NT-1){1'b0}}, 1'b1} << par[xth])) & ~me & ~desc
                                  : {NT{1'b0}};
  reg [TW-1:0] fslot;
  always @* begin
    fslot = {TW{1'b0}};
    for (i = NT-1; i >= 0; i = i - 1) if (freev[i]) fslot = i[TW-1:0];
  end
  wire any_free = |freev;
  wire do_spin  = xv & (op == O_SPIN);
  assign spawn_ack = spawn_req & any_free & ~do_spin;

  // A join must see the family as this same instruction leaves it.
  wire childless = (desc == {NT{1'b0}} & ~(do_spin & any_free)) | (op == O_CUT & ~ir[16]);
  wire at_once = is_t ? (dly <= {11'd0, lag}) : is_w ? hfound : (joins & childless);
  wire [15:0] nt = is_t ? xt + dly : is_w ? now - {12'd0, hk} : xt;

  // ------------------------------------------------------------ thread pick
  // Oldest logical time first, then lowest id.
  reg [NT-1:0] rdy;
  always @* for (i = 0; i < NT; i = i + 1)
    rdy[i] = (st[i] == S_READY) & ~(xv & xth == i[TW-1:0]) & ~(dv & dth == i[TW-1:0]);
  wire [5:0] key [0:2*NT-1];
  wire [TW-1:0] kid [0:2*NT-1];
  generate
    for (g = 0; g < NT; g = g + 1) begin : gl
      wire [4:0] age = now[4:0] - tm[g][4:0];
      assign key[NT+g] = rdy[g] ? {1'b1, age} : 6'd0;
      assign kid[NT+g] = g[TW-1:0];
    end
    for (g = 1; g < NT; g = g + 1) begin : gt
      wire r = key[2*g+1] > key[2*g];
      assign key[g] = r ? key[2*g+1] : key[2*g];
      assign kid[g] = r ? kid[2*g+1] : kid[2*g];
    end
  endgenerate
  assign key[0] = 6'd0;
  assign kid[0] = {TW{1'b0}};
  wire          pick_v = key[1][5];
  wire [TW-1:0] pick   = kid[1];

  // Peek at the instruction in D: does it end this thread's instant, and if
  // not, where does it probably go next?
  wire [3:0] q_op = imem_q[31:28];
  wire       q_block = (q_op != O_LDI) & (|imem_q[27:18]);
  wire       q_jump = (q_op == O_BR & (imem_q[17:14] == 4'd0 | imem_q[17:14] == 4'd13 |
                                     (imem_q[17:14] != 4'd14 & imem_q[8:0] <= dpc)))
                    | (q_op == O_CUT & imem_q[9]);
  wire       q_loop = (q_op == O_PIN | q_op == O_OUT | q_op == O_IN | q_op == O_OUTC | q_op == O_INC | q_op == O_OUTS)
                    & (imem_q[17:16] != 2'd0);
  wire [8:0] q_next = q_jump ? imem_q[8:0] :
                      q_loop ? dpc - ((imem_q[17:16] == 2'd1) ? 9'd0 : (imem_q[17:16] == 2'd2) ? 9'd1 : 9'd3)
                             : dpc + 9'd1;

  // When the running thread did something that could put an earlier thread in
  // the queue, throw the younger work away and choose again next cycle.
  // Catching up: a thread that steps to a time already past, while no one else
  // is ready, is by definition next.  It runs on without a gap.
  // The same holds for an edge found in the history.
  wire past    = (am == A_IMM) ? (aa != 7'd0) & (aa < {2'd0, lag}) : is_w & hfound & (hk != 4'd0);
  wire step_ok = xv & ~pop_wait & past &
                 (op != O_SPIN) & (op != O_CUT) & ~(|rdy) & ~(dv & dth != xth);
  wire runs    = cont | step_ok;

  wire redo = xv & ~runs & (at_once | do_spin | ended | (op == O_CUT) | pop_wait);

  wire wrong  = runs & ~(dv & dpc == npc);
  wire drop   = xv & ~runs & dv & (dth == xth);             // it did not run on after all
  wire q_step = ((imem_q[27:25] == A_IMM) ? (imem_q[24:22] == 3'd0) : (imem_q[27:25] != A_REG & imem_q[27:25] != A_SYS)) & (q_op != O_SPIN) & (q_op != O_CUT);
  wire follow = dv & ~drop & (~q_block | (q_step & ~pick_v));
  // SPIN and CUT change the ready set; a pick in the same cycle would not see it.
  wire pick_ok = pick_v & ~(xv & (op == O_SPIN | op == O_CUT));
  assign imem_en   = ~kill_all & (wrong | (~redo & (follow | pick_ok)));
  assign imem_addr = wrong ? npc : follow ? q_next : pc[pick];

  // --------------------------------------------------------- register write
  reg         we;
  reg  [4:0]  wa;
  reg  [15:0] wd;
  wire [15:0] src = ir[9] ? {7'd0, ir[8:0]} : vb;
  wire [15:0] addsub = (ir[17:14] == 4'd1) ? va + src : va - src;
  always @* begin
    we = 1'b0; wa = ra; wd = va;
    case (op)
      O_OUT: begin we = ~ir[4]; wd = ir[6] ? {va[14:0], 1'b0} : {1'b0, va[15:1]}; end
      O_IN:  begin we = ~ir[4]; wd = ir[6] ? {va[14:0], i_bit} : {i_bit, va[15:1]}; end
      O_BR:  begin
        we = (cond == 4'd4) | (cond == 4'd13);
        wd = (cond == 4'd4) ? va - 16'd1 : {7'd0, pcp1};
      end
      O_LDI: begin we = 1'b1; wa = rmap(xf, ir[27:24]); wd = ir[15:0]; end
      O_FIFO: begin we = is_pop & pop_ok; wd = {txd, txd}; end
      O_ALU: begin
        we = 1'b1;
        case (ir[17:14])
          4'd0: wd = src;
          4'd1, 4'd2: wd = addsub;
          4'd3: wd = va & src;
          4'd4: wd = va | src;
          4'd5: wd = va ^ src;
          4'd6: wd = va << src[3:0];
          4'd7: wd = va >> src[3:0];
          4'd8: wd = xt - src;
          4'd12: wd = {src[7:0], src[15:8]};
          4'd13: wd = crc[xf][31:16];
          4'd14: wd = crc[xf][15:0];
          default: we = 1'b0;
        endcase
      end
      default: ;
    endcase
    we = we & xv;
  end

  // ------------------------------------------------------------------ flags
  reg nT;
  always @* begin
    nT = xT;
    case (op)
      O_IN:  nT = ir[3] ? (s_a == s_b) : i_bit;
      O_INC: nT = xT | (i_bit != cb);
      O_ALU: case (ir[17:14])
        4'd9:  nT = (va == src);
        4'd10: nT = (va < src);
        4'd11: nT = va[src[3:0]];
        4'd15: nT = ^(va & src);
        default: ;
      endcase
      O_FIFO: if (ir[8] & is_pop) nT = pop_ok;
      O_SPIN: nT = any_free;
      O_SYS: if (ir[17:14] == 4'd7) nT = ir[0];
      default: ;
    endcase
  end
  wire [4:0] nn = (op == O_SETN) ? (ir[5] ? va[4:0] : ir[4:0]) - 5'd1 :
                  looping ? xn - 5'd1 : xn;
  wire [1:0] nf = (op == O_SYS & ir[17:14] == 4'd6) ? ir[1:0] : xf;

  // CRCs are left-aligned, so the lowest set bit of the polynomial marks the width.
  wire [31:0] pol   = poly[xf];
  wire [31:0] cmask = pol | (~pol + 32'd1);
  wire [31:0] csh   = {crc[xf][30:0], 1'b0};
  wire        c_in  = (is_in ? i_bit : o_raw) ^ cb;

  // ------------------------------------------------------------- sequential
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      now <= 16'd0;
      dv <= 1'b0; dnew <= 1'b0; dth <= {TW{1'b0}}; dpc <= 9'd0; ir <= 32'd0;
      xv <= 1'b0; xth <= {TW{1'b0}}; xpc <= 9'd0; xt <= 16'd0; xn <= 5'd0; xT <= 1'b0; xf <= 2'd0;
      pin_o <= 16'd0; pin_oe <= 16'd0; vlow <= 8'd0;
      ev_late <= 1'b0; ev_spin <= 1'b0; ev_ovf <= 1'b0; sig <= 4'd0;
      for (i = 0; i < HD; i = i + 1) hist[i] <= 32'd0;
      for (i = 0; i < FD; i = i + 1) begin f0[i] <= 24'd0; f1[i] <= 24'd0; fz[i] <= 24'd0; end
      for (i = 0; i < 32; i = i + 1) rf[i] <= 16'd0;
      for (i = 0; i < 4; i = i + 1) begin
        crc[i] <= 32'd0; poly[i] <= 32'd0; run[i] <= 3'd0;
        lastb[i] <= 1'b0; line[i] <= 1'b0; pinx[i] <= 5'd0;
      end
      for (i = 0; i < NT; i = i + 1) begin
        st[i] <= S_FREE; pc[i] <= 9'd0; tm[i] <= 16'd0; cnt[i] <= 5'd0; tf[i] <= 1'b0;
        fr[i] <= 2'd0; anc[i] <= {NT{1'b0}}; par[i] <= {TW{1'b0}}; wm[i] <= 3'd0; wp[i] <= 5'd0;
      end
    end else begin
      now <= now + 16'd1;
      ev_late <= 1'b0; ev_spin <= 1'b0; ev_ovf <= 1'b0; sig <= 4'd0;

      // inputs: hist[k] holds the pins as they were at logical time now-k
      hist[0] <= pins_now;
      for (i = 1; i < HD; i = i + 1) hist[i] <= hist[i-1];

      // outputs: apply this cycle's slot, then clear it for reuse
      for (i = 0; i < 16; i = i + 1) begin
        if      (f0[now[FW-1:0]][i]) begin pin_o[i] <= 1'b0; pin_oe[i] <= 1'b1; end
        else if (f1[now[FW-1:0]][i]) begin pin_o[i] <= 1'b1; pin_oe[i] <= ~cfg_od[i]; end
        else if (fz[now[FW-1:0]][i]) pin_oe[i] <= 1'b0;
      end
      for (i = 0; i < 8; i = i + 1) begin
        if      (f0[now[FW-1:0]][16+i]) vlow[i] <= 1'b1;
        else if (f1[now[FW-1:0]][16+i] | fz[now[FW-1:0]][16+i]) vlow[i] <= 1'b0;
      end
      for (i = 0; i < FD; i = i + 1) begin
        if (i[FW-1:0] == now[FW-1:0]) begin
          f0[i] <= 24'd0; f1[i] <= 24'd0; fz[i] <= 24'd0;
        end else if (i[FW-1:0] == slot) begin
          f0[i] <= f0[i] | w0; f1[i] <= f1[i] | w1; fz[i] <= fz[i] | wz;
        end
      end

      // waits that need no issue slot
      for (i = 0; i < NT; i = i + 1) begin
        case (st[i])
          S_TIMER: if (tm[i] == now) st[i] <= S_READY;
          S_PIN: if ((wm[i] == A_POS &  hist[0][wp[i]] & ~hist[1][wp[i]]) |
                     (wm[i] == A_NEG & ~hist[0][wp[i]] &  hist[1][wp[i]]) |
                     (wm[i] == A_ANY & (hist[0][wp[i]] ^ hist[1][wp[i]])) |
                     (wm[i] == A_HI  &  hist[0][wp[i]]) |
                     (wm[i] == A_LO  & ~hist[0][wp[i]])) begin
            st[i] <= S_READY; tm[i] <= now;
          end
          S_POP: if (tx_ne[wp[i][1:0]]) begin st[i] <= S_READY; tm[i] <= now; end
          default: ;
        endcase
      end

      // host start
      if (spawn_ack) begin
        st[fslot] <= S_READY; pc[fslot] <= spawn_pc; tm[fslot] <= now; cnt[fslot] <= 5'd0;
        tf[fslot] <= 1'b0; fr[fslot] <= spawn_frame; anc[fslot] <= {NT{1'b0}};
        par[fslot] <= {TW{1'b0}};
      end

      if (we) rf[wa] <= wd;

      if (xv) begin
        if ((is_out | op == O_PIN) & late) ev_late <= 1'b1;
        if (is_in & lag > 5'd15) ev_late <= 1'b1;
        if (is_push & rx_full[ch]) ev_ovf <= 1'b1;
        if (op == O_SIG) sig <= ir[3:0];

        // per-frame line monitors
        if (is_io & ir[2]) line[xf] <= is_in ? s_a : o_lvl;
        if (is_io & ir[0]) begin
          run[xf]   <= (run[xf] == 3'd0 | m_bit != lastb[xf]) ? 3'd1 :
                       (run[xf] == 3'd7) ? 3'd7 : run[xf] + 3'd1;
          lastb[xf] <= m_bit;
        end
        if (op == O_OUTC | op == O_INC) begin if (!ir[4]) crc[xf] <= csh; end
        else if (is_io & ir[1] & op != O_OUTS) crc[xf] <= csh ^ (c_in ? pol : 32'd0);
        if (op == O_SYS) case (ir[17:14])
          4'd0: crc[xf] <= 32'd0;
          4'd1: crc[xf] <= cmask;
          4'd2: poly[xf][31:16] <= va;
          4'd3: poly[xf][15:0]  <= va;
          4'd4: begin run[xf] <= 3'd0; line[xf] <= ir[0]; end
          4'd5: pinx[xf] <= ir[4:0];
          default: ;
        endcase

        // SPIN
        if (do_spin) begin
          if (any_free) begin
            st[fslot] <= S_READY; pc[fslot] <= ir[8:0]; tm[fslot] <= xt; cnt[fslot] <= 5'd0;
            tf[fslot] <= 1'b0; fr[fslot] <= ir[13] ? ir[15:14] : xf;
            anc[fslot] <= anc[xth] | me; par[fslot] <= xth;
          end else ev_spin <= 1'b1;
        end

        // save, or keep running
        if (!runs) begin
          pc[xth]  <= pop_wait ? xpc : npc;
          tm[xth]  <= pop_wait ? xt : nt;
          cnt[xth] <= nn; tf[xth] <= nT; fr[xth] <= nf;
          wm[xth]  <= am; wp[xth] <= pop_wait ? {3'd0, ch} : wpin;
          st[xth]  <= pop_wait ? S_POP : ended ? S_FREE : at_once ? S_READY :
                      is_t ? S_TIMER : is_w ? S_PIN : S_JOIN;
        end

        // CUT
        for (i = 0; i < NT; i = i + 1) if (victims[i]) st[i] <= S_FREE;
        if (usurp) begin
          anc[xth] <= anc[par[xth]]; par[xth] <= par[par[xth]];
          for (i = 0; i < NT; i = i + 1)
            if (desc[i]) anc[i][par[xth]] <= 1'b0;
        end

        // END: forget this thread's id, and wake a joiner left without children
        if (ended) for (i = 0; i < NT; i = i + 1) begin
          anc[i][xth] <= 1'b0;
          if (isjoin[i] & anc[xth][i]) begin : jw
            reg other;
            other = 1'b0;
            for (j = 0; j < NT; j = j + 1)
              if (j[TW-1:0] != xth && st[j] != S_FREE && anc[j][i]) other = 1'b1;
            if (!other) begin st[i] <= S_READY; tm[i] <= xt; end
          end
        end
      end

      // F -> D
      dv <= imem_en;
      if (wrong)       begin dth <= xth;  dpc <= npc;      dnew <= 1'b0; end
      else if (follow) begin dth <= dth;  dpc <= q_next;   dnew <= 1'b0; end
      else             begin dth <= pick; dpc <= pc[pick]; dnew <= 1'b1; end

      // D -> X
      xv <= dv & ~wrong & ~redo & ~drop;
      ir <= imem_q;
      if (dv & ~wrong & ~redo & ~drop) begin
        xth <= dth; xpc <= dpc;
      end
      if (dv & ~wrong & ~redo & ~drop & dnew) begin
        xt <= tm[dth]; xn <= cnt[dth]; xT <= tf[dth]; xf <= fr[dth];
      end else if (xv) begin
        xn <= nn; xT <= nT; xf <= nf;
        if (step_ok) xt <= nt;
      end

      if (kill_all) begin
        xv <= 1'b0; dv <= 1'b0;
        for (i = 0; i < NT; i = i + 1) st[i] <= S_FREE;
        for (i = 0; i < FD; i = i + 1) begin f0[i] <= 24'd0; f1[i] <= 24'd0; fz[i] <= 24'd0; end
        pin_oe <= 16'd0; vlow <= 8'd0;
      end
    end
  end
endmodule
