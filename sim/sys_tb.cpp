// Lockstep driver: runs many cases per process.  stdin and stdout are streams
// of 32-bit words, see tools/lockstep.py.
#include "Vsys_top.h"
#include "Vsys_top___024root.h"
#include "verilated.h"
#include <cstdio>
#include <vector>
#include <cstdint>
#define CORE(x) r->sys_top__DOT__sys__DOT__core__DOT__##x
#define TAPE(x) r->sys_top__DOT__sys__DOT__tape__DOT__##x
static uint32_t rd() { uint32_t v; if (fread(&v, 4, 1, stdin) != 1) exit(0); return v; }
int main(int, char**) {
  Vsys_top d;
  auto* r = d.rootp;
  for (;;) {
    uint32_t cyc = rd(), lat = rd(), od = rd(), nsp = rd(), t0 = rd(), flags = rd();
    uint32_t maska = rd(), maskb = rd(), split = rd(), post = rd(), seed = rd();
    for (int i = 0; i < 512; i++) r->sys_top__DOT__imem__DOT__m[i] = rd();
    std::vector<uint32_t> sp(nsp); for (auto& x : sp) x = rd();
    std::vector<uint8_t> tx[4]; size_t tp[4] = {0, 0, 0, 0};
    for (int c = 0; c < 4; c++) { uint32_t n = rd(); for (uint32_t i = 0; i < n; i++) tx[c].push_back(rd()); }
    for (int i = 0; i < 512; i++) r->sys_top__DOT__dmem__DOT__m[i] = rd();
    uint32_t init[40]; for (auto& x : init) x = rd();
    std::vector<uint32_t> pin(cyc); for (auto& x : pin) x = rd();

    d.rst_n = 0; d.clk = 0; d.spawn_req = 0; d.pin_i = 0;
    d.h_reset = 0; d.h_arm = 0; d.h_freeze = 0; d.h_addr_set = 0; d.h_next = 0; d.h_ptr = 0;
    d.eval(); d.rst_n = 1;
    CORE(now) = t0 & 0xffff; TAPE(ep_hi) = t0 >> 16;
    // start from arbitrary register, CRC and polynomial contents
    for (int i = 0; i < 32; i++) CORE(rf)[i] = init[i] & 0xffff;
    for (int i = 0; i < 4; i++) { CORE(crc)[i] = init[32 + i]; CORE(poly)[i] = init[36 + i]; }
    d.cfg_lat = lat; d.cfg_od = od; d.cfg_det = flags & 1; d.cfg_mark = flags >> 1 & 1; d.cfg_wrap = flags >> 2 & 1;
    d.cfg_maska = maska; d.cfg_maskb = maskb; d.cfg_split = split; d.cfg_post = post;
    size_t k = 0; int over = -1; uint32_t lcg = seed | 1, stale = 0, spin = 0, nspin = 0;
    std::vector<uint32_t> out, ev;
    auto log = [&](uint32_t a, uint32_t t) { ev.push_back(a); ev.push_back(t); };
    for (uint32_t c = 0; c < cyc; c++) {
      d.pin_i = pin[c];
      d.h_reset = (c == 0) && !(flags & 8);        // start the ring ...
      d.h_freeze = (c == 0) && (flags & 8);        // ... or keep the memory for data only
      lcg = lcg * 1664525u + 1013904223u;          // the host reads memory at random moments
      d.h_addr_set = (lcg >> 28) == 0; d.h_next = (lcg >> 28) == 1; d.h_ptr = lcg >> 8 & 511;
      d.spawn_req = k < nsp && c >= 8; if (k < nsp) { d.spawn_pc = sp[k] & 511; d.spawn_frame = sp[k] >> 9; }
      uint32_t ne = 0, td = 0;
      for (int i = 0; i < 4; i++) if (tp[i] < tx[i].size()) { ne |= 1 << i; td |= (uint32_t)tx[i][tp[i]] << (8 * i); }
      d.tx_ne = ne; d.tx_data = td; d.eval();
      // the two caches must hold what is in the memory behind them
      auto& M = r->sys_top__DOT__dmem__DOT__m;
      if (TAPE(hq_v) && TAPE(hq) != M[TAPE(h_addr)]) log(11u << 28 | 1, c);
      stale = TAPE(hq_v) ? 0 : stale + 1;                      // and the host's word must arrive
      if (stale == 100) log(11u << 28 | 3, c);
      if (TAPE(head_v)) {
        uint32_t want = M[TAPE(head_a)];
        if (TAPE(put_v) && (TAPE(put_a) >> 1) == TAPE(head_a))
          want = (TAPE(put_a) & 1) ? (want & 0xffff) | TAPE(put_d) << 16 : (want & 0xffff0000) | TAPE(put_d);
        if (TAPE(head_d) != want) log(11u << 28 | 2, c);
      }
      bool owe_late = false;
      if (CORE(xv)) {
        uint32_t lag = (CORE(now) - CORE(xt)) & 0xffff, t = c - lag, ir = CORE(ir);
        if (lag & 0x8000) log(10u << 28, c);                  // an instruction ahead of its own time
        uint32_t o = ir >> 28;                                 // an output that misses its slot must raise the flag
        owe_late = lag >= lat && (o == 1 || o == 11 || o == 13 || (o == 14 && !(ir >> 5 & 1)) ||
                                  (o == 0 && ((ir >> 5 & 3) != 3 || (ir >> 12 & 3) != 3)));
        // so must a read or a wait that reaches back further than the history goes
        uint32_t am = o == 5 ? 0 : ir >> 25 & 7, cnd = ir >> 14 & 15;
        if (lag > 15 && (o == 2 || o == 12 || (o == 14 && (ir >> 5 & 1)) || (o == 3 && (cnd == 5 || cnd == 6)))) owe_late = true;
        if ((am >= 2 && am <= 4 && lag > 16) || ((am == 5 || am == 6) && lag > 15)) owe_late = true;
        // an instruction may be tried again, but not for ever
        spin = CORE(retry) ? spin + 1 : 0;
        if (spin == 200) log(11u << 28 | 0, c);
        if (over < 0 && lag >= lat) over = (int)(c - lag + lat);
        if (CORE(fx)) {
          // what this instruction is about to see: who runs, where, and a hash of all architectural state
          uint32_t f = CORE(xf), h = 0;
          for (int i = 0; i < 32; i++) h = h * 31 + CORE(rf)[i];
          h = h * 31 + (CORE(crc)[f] & 0xffff); h = h * 31 + (CORE(crc)[f] >> 16);
          h = h * 31 + (CORE(poly)[f] & 0xffff); h = h * 31 + (CORE(poly)[f] >> 16);
          h = h * 31 + (CORE(run)[f] | CORE(lastb)[f] << 3 | CORE(line)[f] << 4 | CORE(pinx)[f] << 5 | CORE(mp)[f] << 10);
          log(8u << 28 | CORE(xth) << 17 | CORE(xpc) << 8 | CORE(xfl) << 7 | CORE(xn) << 2 | f, t);
          log(9u << 28 | (h & 0x0fffffff), t);
          if ((ir >> 28) == 6 && !CORE(any_free)) log(4u << 28, t);
          if ((ir >> 28) == 15 && (ir >> 14 & 15) == 1) log(3u << 28 | (ir & 15), t);
          if (CORE(rec_v)) log(1u << 28 | CORE(rec_kind) << 16 | CORE(rec_data), t);
          if ((ir >> 28) == 15 && (ir >> 14 & 15) == 5) log(6u << 28 | (ir & 3), t);
          if (CORE(dm_put)) log(7u << 28 | CORE(dm_addr) << 16 | CORE(dm_d), t);
        }
      }
      if (d.spawn_ack) log(2u << 28 | sp[k], c);
      bool ack = d.spawn_ack; uint32_t pp = d.tx_pop;
      d.clk = 1; d.eval(); if (ack) k++;
      for (int i = 0; i < 4; i++) if (pp >> i & 1) tp[i]++;
      if (d.ev_late) log(5u << 28, c);
      else if (owe_late) log(12u << 28, c);
      if (d.ev_spin) nspin++;                                   // the fork-failed pulse the host flag is made from
      d.clk = 0; d.eval(); out.push_back(d.pin_oe << 16 | d.pin_o);
    }
    uint32_t h[4] = {(uint32_t)over, (uint32_t)(ev.size() / 2),
                     (uint32_t)(d.wp | d.rp << 16), (uint32_t)(d.frozen | d.trig << 1 | d.ovf << 2 | d.dropped << 3 | TAPE(put_v) << 4 | d.max_lag << 8 | (nspin & 0xffff) << 16)};
    fwrite(h, 4, 4, stdout);
    fwrite(ev.data(), 4, ev.size(), stdout); fwrite(out.data(), 4, out.size(), stdout);
    for (int i = 0; i < 512; i++) { uint32_t v = r->sys_top__DOT__dmem__DOT__m[i]; fwrite(&v, 4, 1, stdout); }
    fflush(stdout);
  }
}
