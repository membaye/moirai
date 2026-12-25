# SPDX-License-Identifier: Apache-2.0
"""Reference model: an ideal, infinitely fast Moirai.

Deliberately not a model of the pipeline.  It is a plain discrete-event loop:
at each instant, run every thread whose time has come, lowest id first, until
it moves on.  There is no history buffer, no schedule buffer and no lag.
If the chip matches this, its scheduling is invisible.
"""
M = 0xffff
FREE, RUN, PIN, POP, JOIN = range(5)

class Livelock(Exception): pass

class Th:
    __slots__ = 'st pc t n T f anc par wm wp'.split()
    def __init__(s): s.st = FREE; s.anc = set(); s.pc = s.t = s.n = s.T = s.f = s.par = s.wm = s.wp = 0

class Golden:
    def __init__(s, prog, lat=8, od=0, nt=16, tx=None, det=False, mark=False, mem=None, obs=None, init=None):
        """tx: bytes waiting in each host FIFO from the start.
        obs: instead of tx, what the threads of a recorded run saw in each FIFO,
             as lists of (time, value) per channel.  The run then replays exactly."""
        s.prog = list(prog) + [0xF << 28 | 7 << 25] * (512 - len(prog))
        s.lat, s.od, s.nt = lat, od, nt
        s.th = [Th() for _ in range(nt)]
        s.r = [0] * 32; s.crc = [0]*4; s.poly = [0]*4; s.run = [0]*4; s.last = [0]*4; s.line = [0]*4; s.px = [0]*4
        s.tx = [list(x) for x in (tx or [[], [], [], []])]
        s.o = s.oe = 0; s.low = 0
        s.sched = {}; s.recs = []; s.sigs = []; s.spinfail = 0; s.failed = []
        s.det, s.mark = det, mark
        s.mem = list(mem) if mem else [0] * 1024; s.mp = [0] * 4      # data memory, 16-bit halves
        s.obs = [list(x) for x in obs] if obs is not None else None
        s.tapectl = 0; s.puts = []; s.mp_max = 0
        s.ring_lo = None; s.ring_T = None       # first instant a thread touched memory at or above ring_lo
        if init: s.r = [x & M for x in init[:32]]; s.crc = list(init[32:36]); s.poly = list(init[36:40])
        s.cov = __import__('collections').Counter(); s.steps = 0
    def reg(s, f, i): return i & 7 if i & 8 else f * 8 + (i & 7)

    def run_until(s, t0, t1, ext, spawns):
        """ext(t) = external pins seen at logical time t. Yields (t, o, oe, wires) after each cycle t."""
        prev = 0
        for T in range(t0, t1):
            # writes land in the wires two cycles after their slot
            for (k, v) in s.sched.get(('v', T - 2), {}).items():
                s.low = s.low & ~(1 << k) | (int(v == 0) << k)
            w = [0 if (s.low >> k & 1 or s.low >> (k + 4) & 1) else 1 for k in range(4)]
            vv = sum(b << k for k, b in enumerate(w)); cur = ext(T) | (vv | vv << 4) << 16
            s.cur = cur
            for h in s.th:
                if h.st == PIN:
                    a, b = prev >> h.wp & 1, cur >> h.wp & 1
                    if {2: b > a, 3: b < a, 4: a != b, 5: b == 1, 6: b == 0}[h.wm]: h.st = RUN; h.t = T
                elif h.st == POP and s.obs is not None:
                    q = s.obs[h.wp]
                    if q and q[0][0] == T: h.st = RUN; h.t = T
            for (pc, f) in spawns.get(T, []):
                k = next(i for i, h in enumerate(s.th) if h.st == FREE); h = s.th[k]
                h.st = RUN; h.pc = pc; h.t = T; h.f = f; h.n = h.T = 0; h.anc = set()
            guard = 0
            while True:
                k = next((i for i, h in enumerate(s.th) if h.st == RUN and h.t == T), None)
                if k is None: break
                while s.step(k, T):
                    guard += 1
                    if guard > 200: raise Livelock
                guard += 1
                if guard > 200: raise Livelock
            for (k, v) in s.sched.pop(('p', T), {}).items():
                if v == 0: s.o &= ~(1 << k); s.oe |= 1 << k
                elif v == 1:
                    s.o |= 1 << k; s.oe = s.oe & ~(1 << k) | (0 if s.od >> k & 1 else 1 << k)
                else: s.oe &= ~(1 << k)
            yield T, s.o, s.oe, vv
            prev = cur

    def drive(s, p, v, T):
        if p >= 24: return
        d = s.sched.setdefault(('v' if p >= 16 else 'p', T + s.lat), {})
        k = p - 16 if p >= 16 else p
        d[k] = min(v, d.get(k, 3))

    def desc(s, k): return [i for i, h in enumerate(s.th) if h.st != FREE and k in h.anc]

    def step(s, k, T):
        """One instruction of thread k at instant T. True = still running at T."""
        s.steps += 1
        h = s.th[k]; f = h.f; w = s.prog[h.pc]
        op = w >> 28; am = w >> 25 & 7; aa = w >> 18 & 127; lo = w & 0x3ffff
        nxt = h.pc + 1 & 511
        s.cov[('pin out in br alu ldi spin cut fifo setn sys outc inc outs wio misc'.split()[op])] += 1
        delay = None
        if am == 1:
            v = s.r[s.reg(f, aa & 15)]
            delay = [v, v // 2, v // 4, v + v // 2 & M][aa >> 4 & 3]
        elif am == 0: delay = aa
        P = lambda x: (x ^ s.px[f]) & 31
        look = lambda x: s.cur >> x & 1
        loopb = (lo >> 16 & 3) if op in (0, 1, 2, 11, 12, 13, 14) else 0
        n = h.n; me_f = f
        wpin = P(aa & 31)
        if op == 5:
            s.r[s.reg(f, w >> 24 & 15)] = w & M; am = 0; delay = 0; aa = 0
        elif op == 0:
            for q in (lo & 127, lo >> 7 & 127):
                if q >> 5 < 3: s.drive(P(q & 31), q >> 5, T)
        elif op in (1, 2, 11, 12, 13):
            p = P(lo >> 11 & 31); q = p ^ 1; ri = s.reg(f, lo >> 7 & 15); v = s.r[ri]
            msb, inv, hold, pair, nrzi, fc, fr = (lo >> b & 1 for b in (6, 5, 4, 3, 2, 1, 0))
            top = s.crc[f] >> 31
            if op in (1, 11, 13):
                raw = top if op == 11 else 1 - s.last[f] if op == 13 else (v >> 15 if msb else v & 1)
                b = raw ^ inv; lvl = b
                if nrzi: lvl = s.line[f] if b else 1 - s.line[f]; s.line[f] = lvl
                s.drive(p, lvl, T)
                if pair: s.drive(q, 1 - lvl, T)
                if op == 1 and not hold: s.r[ri] = (v << 1 & M) if msb else v >> 1
                data = raw
            else:
                x = look(p); b = (1 if x == s.line[f] else 0) if nrzi else x
                b ^= inv
                if nrzi: s.line[f] = x
                if op == 2:
                    h.T = int(x == look(q)) if pair else b
                    if not hold: s.r[ri] = (v << 1 & M | b) if msb else (v >> 1 | b << 15)
                else: h.T |= int(b != top)
                data = b
            if op in (11, 12):
                if not hold: s.crc[f] = s.crc[f] << 1 & 0xffffffff
            elif fc and op != 13: s.crc[f] = (s.crc[f] << 1 & 0xffffffff) ^ (s.poly[f] if data ^ top else 0)
            if fr:
                s.run[f] = min(7, s.run[f] + 1) if s.run[f] and b == s.last[f] else 1
                s.last[f] = b
        elif op == 3:
            c = lo >> 14; ri = s.reg(f, lo >> 9 & 15); v = s.r[ri]; pn = P(lo >> 9 & 31)
            hit = s.run[f] == (lo >> 9 & 7) and (not lo >> 12 & 1 or s.last[f] == 1)
            empty = False
            if c == 12:
                cb = (lo >> 9 & 3) ^ f
                if s.obs is not None: empty = s.obs[cb].pop(0)[1] >> 8 & 1 == 1
                else: empty = not s.tx[cb]
                if s.det: s.recs.append((T, 12 + cb, 0x100 if empty else 0x200))
            tk = [1, v == 0, v != 0, v & 1, v != 1, look(pn), not look(pn), h.T, not h.T, hit, not hit,
                  v >> 15, empty, 1, 1, s.last[f]][c]
            if c == 4: s.r[ri] = v - 1 & M
            if c == 13: s.r[ri] = nxt
            if tk: nxt = v & 511 if c == 14 else lo & 511
        elif op == 4:
            fn = lo >> 14; ri = s.reg(f, lo >> 10 & 15); d = s.r[ri]
            # the source shares its read port with a register delay
            x = lo & 511 if lo >> 9 & 1 else s.r[s.reg(f, aa & 15 if am == 1 else lo & 15)]
            if fn == 9: h.T = int(d == x)
            elif fn == 10: h.T = int(d < x)
            elif fn == 11: h.T = d >> (x & 15) & 1
            elif fn == 15: h.T = bin(d & x).count('1') & 1
            else:
                s.r[ri] = [x, d + x, d - x, d & x, d | x, d ^ x, d << (x & 15), d >> (x & 15), T - x, 0, 0, 0,
                           (x >> 8 | x << 8), s.crc[f] >> 16, s.crc[f]][fn] & M
        elif op == 6:
            j = next((i for i, g in enumerate(s.th) if g.st == FREE), None)
            h.T = int(j is not None)
            if j is None: s.spinfail += 1; s.failed.append(T)
            else:
                g = s.th[j]; g.st = RUN; g.pc = lo & 511; g.t = T; g.n = g.T = 0
                g.f = lo >> 14 & 3 if lo >> 13 & 1 else f
                g.anc = h.anc | {k}; g.par = k
        elif op == 7:
            if lo >> 16 & 1:
                p = h.par
                if p in h.anc:
                    s.cov['usurp'] += 1; mine = set(s.desc(k))
                    for i in s.desc(p):
                        if i != k and i not in mine: s.th[i].st = FREE
                    s.th[p].st = FREE
                    h.anc = set(s.th[p].anc); h.par = s.th[p].par
                    for i in mine: s.th[i].anc.discard(p)
            else:
                for i in s.desc(k): s.th[i].st = FREE
            if lo >> 9 & 1: nxt = lo & 511
        elif op == 8:
            ch = (lo >> 10 & 3) ^ f; ri = s.reg(f, lo >> 12 & 15)
            if lo >> 17:
                if lo >> 9 & 1: s.recs.append((T, 8 + ch, s.r[ri]))
                else: s.recs.append((T, 4 + ch, s.r[ri] >> 8 if lo >> 16 & 1 else s.r[ri] & 255))
            else:
                tr = lo >> 8 & 1
                if s.obs is not None:
                    q = s.obs[ch]; got = None
                    if q and q[0][0] == T: got = q.pop(0)[1]
                    have = got is not None and not got >> 8 & 1; b = (got or 0) & 255
                    if got is None and tr: raise RuntimeError(f'replay: no FIFO record for the try-pop at {T}')
                else:
                    have = bool(s.tx[ch]); b = s.tx[ch].pop(0) if have else 0
                if have:
                    s.r[ri] = b << 8 | b
                    if tr: h.T = 1
                    if s.det: s.recs.append((T, 12 + ch, b))
                elif tr:
                    h.T = 0
                    if s.det: s.recs.append((T, 12 + ch, 0x100))
                else: h.st = POP; h.wp = ch; return False
        elif op == 9:
            n = ((s.r[s.reg(f, lo >> 10 & 15)] if lo >> 5 & 1 else lo) - 1) & 31
        elif op == 10:
            fn = lo >> 14; v = s.r[s.reg(f, lo >> 10 & 15)]
            if fn == 0: s.crc[f] = 0
            elif fn == 1:
                p = s.poly[f]; width = 32 - (p & -p).bit_length() + 1 if p else 0
                s.crc[f] = (0xffffffff << 32 - width) & 0xffffffff
            elif fn == 2: s.poly[f] = s.poly[f] & M | v << 16
            elif fn == 3: s.poly[f] = s.poly[f] & ~M | v
            elif fn == 4: s.run[f] = 0; s.line[f] = lo & 1
            elif fn == 5: s.px[f] = lo & 31
            elif fn == 6: me_f = lo & 3
            elif fn == 7: h.T = lo & 1
        elif op == 14:
            p = P(lo >> 11 & 31); ri = s.reg(f, lo >> 7 & 15); v = s.r[ri]
            msb, inp, hold, z = (lo >> b & 1 for b in (6, 5, 4, 1)); wd = 2 << (lo >> 2 & 3)
            if inp:
                g = sum(look(p + i) << i for i in range(wd) if p + i < 32)
                if not hold: s.r[ri] = g if wd == 16 else ((v << wd | g) if msb else (v >> wd | g << 16 - wd)) & M
            else:
                g = v if wd == 16 or not msb else v >> 16 - wd
                for i in range(wd):
                    if p + i < 24: s.drive(p + i, 2 if z else g >> i & 1, T)
                if not hold and not z and wd != 16: s.r[ri] = (v << wd if msb else v >> wd) & M
        elif op == 15:
            fn = lo >> 14; ri = s.reg(f, lo >> 10 & 15)
            if fn in (3, 4) and s.ring_lo is not None and s.mp[f] >= s.ring_lo and s.ring_T is None: s.ring_T = T
            if fn == 1:
                s.sigs.append((T, lo & 15))
                if s.mark: s.recs.append((T, 3, (lo & 15) << 9 | h.pc))
            elif fn == 2: s.mp[f] = s.r[ri] & 1023
            elif fn == 3: s.r[ri] = s.mem[s.mp[f]]; s.mp_max = max(s.mp_max, s.mp[f]); s.mp[f] = s.mp[f] + 1 & 1023
            elif fn == 4: s.mem[s.mp[f]] = s.r[ri]; s.puts.append((T, s.mp[f], s.r[ri])); s.mp_max = max(s.mp_max, s.mp[f]); s.mp[f] = s.mp[f] + 1 & 1023
            elif fn == 5:
                s.tapectl += 1
                if lo & 1: s.recs.append((T, 3, 2 << 13 | k << 9 | h.pc))
        if loopb and n:
            n -= 1; nxt = h.pc - (0, 0, 1, 3)[loopb] & 511
        h.n = n; h.pc = nxt; h.f = me_f
        if am == 0 and aa == 0: return True
        if am <= 1: h.t = T + delay
        elif am == 7:
            if aa & 1:
                if s.desc(k): h.st = JOIN; s.cov['joinwait'] += 1
            else:
                h.st = FREE; up = set(h.anc)
                for g in s.th: g.anc.discard(k)
                for i in up:
                    g = s.th[i]
                    if g.st == JOIN and not s.desc(i): g.st = RUN; g.t = T
        elif am == 5 and look(wpin) or am == 6 and not look(wpin): pass
        else: h.st = PIN; h.wm = am; h.wp = wpin
        return False
