#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Random programs: the RTL against the ideal reference model.

Every case compares the pins cycle by cycle, every instruction executed (which
thread, where, and a hash of all registers before it) and the stream of thread
records.  Some cases use the SRAM as data memory and compare every store and
the final contents.  Some run the trace ring and compare what it recorded,
record by record and time stamp by time stamp, with what the model says
happened.  Some do both at once, in two halves of the memory.

    sh sim/build.sh && python3 tools/lockstep.py 6000 any-seed
"""
import random, struct, subprocess, sys, collections, os
sys.path.insert(0, os.path.dirname(__file__))
from golden import Golden, Livelock
NT = int(os.environ.get('MOIRAI_NT', 16))      # threads in the build under test: MOIRAI_NT=12 sh sim/build.sh
from tape import decode
SIM = os.path.join(os.path.dirname(__file__), '../sim/obj/sys_tb')
END = 0xF << 28 | 7 << 25

class Case:
    """One run: program, stimulus and settings."""
    def __init__(s, **kw):
        s.lat = 10; s.od = 0; s.t0 = 0; s.det = s.mark = s.wrap = False; s.mem_mode = False; s.both = False; s.fam = False
        s.maska = s.maskb = 0; s.split = 0; s.post = 0; s.seed = 1
        s.spawns = []; s.tx = [[], [], [], []]; s.mem = [0] * 1024; s.pins = [0] * 400; s.init = [0] * 40
        s.__dict__.update(kw)

class Sim:
    def __init__(s): s.p = subprocess.Popen([SIM], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    def run(s, c):
        prog = list(c.prog) + [END] * (512 - len(c.prog))
        flags = c.det | c.mark << 1 | c.wrap << 2 | c.mem_mode << 3
        w = [len(c.pins), c.lat, c.od, len(c.spawns), c.t0, flags, c.maska, c.maskb, c.split, c.post, c.seed]
        w += prog + [pc | f << 9 for pc, f in c.spawns]
        for q in c.tx: w += [len(q)] + list(q)
        w += [c.mem[2*i] | c.mem[2*i+1] << 16 for i in range(512)] + list(c.init) + list(c.pins)
        s.p.stdin.write(struct.pack(f'<{len(w)}I', *w)); s.p.stdin.flush()
        rd = lambda n: struct.unpack(f'<{n}I', s.p.stdout.read(4 * n))
        over, ne, ptr, st = struct.unpack('<iIII', s.p.stdout.read(16))
        ev = rd(2 * ne); out = rd(len(c.pins)); mem = rd(512)
        return dict(over=over, ev=list(zip(ev[::2], ev[1::2])), out=out, mem=mem, wp=ptr & 0xffff, rp=ptr >> 16,
                    frozen=st & 1, trig=st >> 1 & 1, ovf=st >> 2 & 1, dropped=st >> 3 & 1, put_pending=st >> 4 & 1,
                    max_lag=st >> 8 & 31, spin_pulses=st >> 16)

def subseq(a, b):
    """Is a a subsequence of b?"""
    it = iter(b)
    return all(x in it for x in a)

def compare(sim, c, stats=None):
    """Returns (error text or None, model, cycles compared)."""
    r = sim.run(c); cyc = len(c.pins); t0 = c.t0; st = stats if stats is not None else collections.Counter()
    end = r['over'] - c.lat - 2 if r['over'] >= 0 else cyc - 24
    g = Golden(c.prog, c.lat, c.od, nt=NT, tx=c.tx, det=c.det, mark=c.mark, mem=c.mem, init=c.init)
    # With a trace ring in the upper half of the memory, a thread that reads or writes there meets records
    # whose arrival depends on the physical cycle, which the model does not have.  Compare up to that instant.
    if c.both: g.ring_lo = 512
    xlog = []; step = g.step
    def logged(k, T):
        # what the simulation logs before each instruction: who runs, where, and a hash of all state
        th = g.th[k]; f = th.f; h = 0
        for v in g.r: h = (h * 31 + v) & 0xffffffff
        for v in (g.crc[f] & 0xffff, g.crc[f] >> 16, g.poly[f] & 0xffff, g.poly[f] >> 16,
                  g.run[f] | g.last[f] << 3 | g.line[f] << 4 | g.px[f] << 5 | g.mp[f] << 10): h = (h * 31 + v) & 0xffffffff
        xlog.append((T, k, th.pc, int(th.T), th.n, f, h & 0x0fffffff))
        return step(k, T)
    g.step = logged
    sp = collections.defaultdict(list)
    for a, t in r['ev']:
        if a >> 28 == 2: sp[t0 + t].append((a & 511, a >> 9 & 3))
    ext = lambda T: c.pins[T - t0 - 1] if T > t0 else 0
    po = {-1: (0, 0)}; wv = {}
    for T, o, oe, vv in g.run_until(t0, t0 + max(end, 0), ext, sp):
        if g.ring_T is not None and T >= g.ring_T: break
        if r['out'][T - t0] != (oe << 16 | o):
            return f"pins differ at cycle {T - t0}: chip {r['out'][T - t0]:08x} model {oe << 16 | o:08x}", g, end
        po[T - t0] = (o & oe) >> 8 & 0x3f, oe & 0xff; wv[T - t0] = vv
    lim = t0 + end if g.ring_T is None else min(t0 + end, g.ring_T)
    for x, t in r['ev']:
        if x >> 28 == 10: return f'cycle {t}: an instruction ran ahead of its logical time', g, end
        if x >> 28 == 11: return f"cycle {t}: " + {0: "an instruction was retried 200 times", 1: "the host's copy of a memory word is stale", 2: "the thread cache holds a stale word", 3: "the host's word was not fetched in 100 cycles"}[x & 3], g, end
        if x >> 28 == 12: return f'cycle {t}: an effect missed its slot, or a read went past the history, and the late flag stayed down', g, end
    # every instruction: same thread, same place, same flag and loop count, same state before it
    ev = r['ev']
    a = [(t0 + t, x >> 17 & 15, x >> 8 & 511, x >> 7 & 1, x >> 2 & 31, x & 3, ev[i + 1][0] & 0x0fffffff)
         for i, (x, t) in enumerate(ev) if x >> 28 == 8 and t0 + t < lim]
    b = [x for x in xlog if x[0] < lim]
    if a != b:
        k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        f = lambda x: 'nothing' if not x else 'time %d thread %d pc %d flag %d loop %d frame %d state %07x' % x[0]
        return f'instruction {k}: chip ran {f(a[k:k+1])}, model {f(b[k:k+1])}', g, end
    st['instructions compared'] += len(a)
    dep = [(t0 + t, a >> 16 & 15, a & 0xffff) for a, t in r['ev'] if a >> 28 == 1]
    a = [x for x in dep if x[0] < lim]; b = [x for x in g.recs if x[0] < lim]
    if a != b:
        k = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return f'thread records differ at #{k}: chip {a[k:k+3]} model {b[k:k+3]}', g, end
    a = [(t0 + t, x & 15) for x, t in r['ev'] if x >> 28 == 3 and t0 + t < lim]; b = [x for x in g.sigs if x[0] < lim]
    if a != b: return f'signals differ: chip {a[:6]} model {b[:6]}', g, end
    a = [t0 + t for x, t in r['ev'] if x >> 28 == 4 and t0 + t < lim]
    if a != [t for t in g.failed if t < lim]: return f'failed forks: chip {a} model {g.failed}', g, end
    n4 = sum(x >> 28 == 4 for x, t in r['ev'])
    if r['spin_pulses'] != n4 & 0xffff: return f"{n4} forks failed but the fork-failed flag pulsed {r['spin_pulses']} times", g, end
    late = [t for x, t in r['ev'] if x >> 28 == 5]
    if r['over'] < 0 and late: return f'late flag at cycle {late[0]} without a late instruction', g, end
    st['records'] += len(b)

    if c.both and (g.ring_T is not None or g.mp_max >= 512 or any(x >> 28 == 7 and (x >> 16 & 1023) >= 512 for x, t in r['ev'])):
        st['ran into the ring'] += 1                           # the program read or stored in the ring: nothing more to say
        return None, g, (end if g.ring_T is None else max(0, min(end, g.ring_T - t0)))
    if c.mem_mode or c.both:
        # the stores a thread made, in order, and then the memory they should leave behind
        puts = [(t0 + t, x >> 16 & 1023, x & 0xffff) for x, t in r['ev'] if x >> 28 == 7]
        a = [x for x in puts if x[0] < lim]; b = [x for x in g.puts if x[0] < lim]
        if a != b: return f'stores differ: chip {a[:4]} model {b[:4]}', g, end
        want = list(c.mem)
        for _, ad, dat in (puts[:-1] if r['put_pending'] else puts): want[ad] = dat    # the last may be on its way
        chip = [h for w in r['mem'] for h in (w & 0xffff, w >> 16)]
        top = 512 if c.both else 1024                         # with a ring, the lower half is the data
        if chip[:top] != want[:top]:
            k = next(i for i in range(top) if chip[i] != want[i])
            return f'data memory differs at {k}: chip {chip[k]:04x} expected {want[k]:04x}', g, end
        st['memories compared'] += 1; st['stores'] += len(puts)
        if c.mem_mode: return None, g, end

    # ---- the ring, against what should be in it
    i = r['rp']; ring = []
    while i != r['wp']:
        ring.append(r['mem'][i]); i = c.split if i == 511 else i + 1
    got = decode(ring)
    marks = [i for i, x in enumerate(got) if x[1] == 3 and x[2] >> 13 == 2]
    ctl = [x & 3 for x, t in r['ev'] if x >> 28 == 6]
    if r['ovf'] and len(ring) != 511 - c.split: return f"full flag with {len(ring)} of {511 - c.split} words used", g, end
    if c.wrap and not ctl and len(dep) + len(sp) + sum((c.pins[k] ^ c.pins[k-1]) & c.maska != 0 for k in range(1, cyc - 8)) > 520 - c.split \
       and len(ring) != 511 - c.split: return f"an overwriting ring that went round holds {len(ring)} words, not {511 - c.split}", g, end
    if not c.wrap and not any(x & 2 for x in ctl):
        # an epoch record must be there exactly when it is needed: at the start, when the upper
        # time bits change, and after 32 records without one
        last = None; n = 0
        for i, w in enumerate(ring):
            if w >> 28 == 2:
                if last is not None and w & 0x0fffffff == last and n < 32: return f'ring word {i}: an epoch record that says nothing new', g, end
                last = w & 0x0fffffff; n = 0
            else:
                if last is None or n >= 32: return f'ring word {i}: a record without its epoch record', g, end
                n += 1
    if marks and not c.wrap and not any(x & 2 for x in ctl):
        # frozen by a thread and never re-armed: the mark, then exactly the configured number of records
        after = len(got) - 1 - marks[0]
        if not r['trig'] or (after != c.post if r['frozen'] else after >= c.post) or (r['frozen'] and not after == c.post):
            if not r['ovf']: return f"freeze: {after} records after the mark, {c.post} configured, frozen {r['frozen']} triggered {r['trig']}", g, end
    if r['frozen'] and not marks and not c.wrap and not r['ovf']: return 'frozen without a freeze mark in the ring', g, end
    want = {0: [], 1: [], 'S': [], 'T': dep}
    if c.maska:
        want[0].append((t0 + 1, 0, c.pins[0]))
        want[0] += [(t0 + k + 1, 0, c.pins[k]) for k in range(1, cyc) if (c.pins[k] ^ c.pins[k-1]) & c.maska]
    drv = lambda k: (wv[k + 1] & 3) << 14 | po[k - 1][0] << 8 | po[k - 1][1]
    if c.maskb:
        want[1] += [(t0 + k + 3, 1, drv(k)) for k in range(1, end - 2) if k == 1 or (drv(k) ^ drv(k - 1)) & c.maskb]   # times up to lim
    want['S'] = [(t, 3, 1 << 13 | f << 9 | pc) for t in sorted(sp) for pc, f in sp[t]]
    src = lambda x: x[1] if x[1] < 2 else 'S' if x[1] == 3 and x[2] >> 13 == 1 else 'T'
    # a thread that freezes or re-arms the ring, an overwriting ring and a full ring
    # all leave less than everything in it: then check that what is there is right
    loose = r['ovf'] or r['dropped'] or c.wrap or any(x >> 28 == 6 for x, t in r['ev'])
    armed = any(x >> 28 == 6 and x & 2 for x, t in r['ev'])
    st['rings loose' if loose else 'rings exact'] += 1
    for name, exp in want.items():
        have = [x for x in got if src(x) == name and x[0] is not None]
        if name == 1: have = [x for x in have if x[0] < lim + 1]
        if armed and name in (0, 1):
            # re-arming adds a record of the current levels: check every record against the levels of its time
            for t, _, dat in have:
                k = t - t0 - (1 if name == 0 else 3)
                ref = c.pins[k] if name == 0 else drv(k) if 1 <= k < end - 1 else dat
                if dat != ref: return f'ring, source {name}: record ({t}, {dat:#06x}) but the levels then were {ref:#06x}', g, end
        elif loose:
            if not subseq(have, exp): return f'ring, source {name}: {have[:4]} is not part of {exp[:4]}', g, end
        else:
            tail = exp[len(have):]                                 # only the very last may not be written yet
            if have != exp[:len(have)] or len(tail) > (2 if name == 'T' else 0) and tail[0][0] < t0 + cyc - 12:
                k = next((i for i, (x, y) in enumerate(zip(have, exp)) if x != y), len(have))
                return f'ring, source {name}, record {k}: chip {have[k:k+3]} model {exp[k:k+3]}', g, end
        st['ring records'] += len(have)
    if r['dropped'] and r['over'] < 0 and not (r['ovf'] or c.wrap or ctl):
        # the flag says an edge or a start was lost: then one must be missing
        if all(len([x for x in got if src(x) == k]) >= len(want[k]) for k in (0, 'S')) and \
           len([x for x in got if x[1] == 1 and x[0] < lim + 1]) >= len(want[1]): return 'edge-lost flag, but every edge is in the ring', g, end
    return None, g, end

def rnd_prog(R, n, mem_mode, both=False):
    P = []; calm = R.random() < .7; hot = R.randrange(12)      # a pin that many waits share
    pinr = lambda: R.choice([0,1,2,3,8,9,16,17,18,19,20,21,22,23] + [R.randrange(32)])
    reg = lambda: R.choice([0,1,2,3,8,9])
    for i in range(n):
        op = R.choices(range(16), [10,10,10,12,8,4,6,5,6,5,5,3,3,3,9,7])[0]
        tgt = R.randrange(n)
        r = R.random()
        if op == 5: P.append(5 << 28 | reg() << 24 | R.choice([R.randrange(4,40), R.randrange(65536)])); continue
        if calm and op in (3,) and r < .5: r = .5
        if r < .20: am, aa = 0, 0
        elif r < .62: am, aa = 0, R.choice([20,33,47,60,90,127] if calm else [1,2,3,5,8,13,20,33,60,127])
        elif r < .72: am, aa = 1, R.randrange(4) << 4 | reg()
        elif r < .93: am, aa = R.randrange(2, 7), pinr() if R.random() < .3 else R.randrange(12) if R.random() < .4 else hot
        elif r < .97: am, aa = 7, 1
        else: am, aa = (7, 0) if R.random() < .3 else (0, 25)
        lo = R.getrandbits(18)
        if op == 0: lo = R.randrange(4) << 16 | R.randrange(4) << 12 | pinr() << 7 | R.randrange(3) << 5 | pinr()
        elif op in (1,2,11,12,13): lo = R.randrange(4) << 16 | pinr() << 11 | reg() << 7 | R.getrandbits(7)
        elif op == 3:
            c = R.randrange(15)
            if c == 14: c = 0                      # random indirect jumps leave the program
            arg = pinr() if c in (5, 6) else R.randrange(16) if c in (9,10) else reg()
            lo = c << 14 | arg << 9 | tgt
        elif op == 4: lo = R.randrange(16) << 14 | reg() << 10 | (512 | R.choice([0,1,2,3,511,255,R.randrange(512)]) if R.random() < .6 else reg())
        elif op == 6: lo = (R.randrange(4) << 14 | 1 << 13 if R.random() < .5 else 0) | tgt
        elif op == 7: lo = R.randrange(2) << 16 | R.randrange(2) << 9 | tgt
        elif op == 8: lo = R.choice([0, 0, 2, 3]) << 16 | reg() << 12 | R.randrange(4) << 10 | R.randrange(2) << 9 | R.randrange(2) << 8
        elif op == 9: lo = R.choice([R.randrange(1, 9), 32 | reg() << 10])
        elif op == 10: lo = R.randrange(8) << 14 | reg() << 10 | (R.choice([0, 1, 16, 20, R.randrange(32)]))
        elif op == 14: lo = R.choice([0, 0, 1, 2]) << 16 | pinr() << 11 | reg() << 7 | R.getrandbits(3) << 4 | R.randrange(4) << 2 | (R.random() < .15) << 1
        elif op == 15:
            fn = R.choice([2, 3, 3, 3, 4, 4]) if mem_mode else R.choice([0, 1, 1, 1, 1, 5] if R.random() < .1 else [0, 1])
            if both and R.random() < .6: fn = R.choice([2, 3, 3, 4, 4])
            lo = fn << 14 | reg() << 10 | R.randrange(16)
            if both and fn == 2:                   # keep the pointer in the data half: load, then seek
                P.append(5 << 28 | (lo >> 10 & 15) << 24 | R.randrange(200))
        P.append(op << 28 | am << 25 | aa << 18 | lo)
    # make hidden state visible: export CRCs, flags and registers as records
    for _ in range(R.randrange(4)):
        at = R.randrange(len(P)); r = reg()
        P[at:at+2] = [4 << 28 | R.choice([13, 14]) << 14 | r << 10, 8 << 28 | 25 << 18 | 1 << 17 | 1 << 9 | r << 12]
    P = P[:n]
    # a small family tree with a join, to exercise END bookkeeping
    if R.random() < .5:
        b = len(P); kids = R.randrange(1, 5)
        P += [6 << 28 | b + kids + 3 + i % 3 for i in range(kids)]
        P += [15 << 28 | 7 << 25 | 1 << 18, 15 << 28 | 1 << 14 | R.randrange(16), 3 << 28 | 90 << 18 | b,
              15 << 28 | R.choice([0, 30, 70]) << 18, 15 << 28 | R.choice([20, 50]) << 18, END]
    return P

def fam_prog(R, n):
    """Mostly forks, cuts, joins and ends, each also combined in one instruction with a wait, a join or an end.
    Families are where an instruction changes what other threads are waiting for, so they get their own diet.
    Every third instruction is a plain wait and every fork or jump lands on one: a child that started by
    forking again at once would pile a whole tree onto one instant, and the chip must keep up to be compared."""
    P = []; pads = list(range(0, n, 3))
    for i in range(n):
        if i % 3 == 0: P.append(15 << 28 | R.choice([2, 3, 5, 7, 11, 16, 24, 37]) << 18); continue
        tgt = R.choice(pads); r = R.random(); w = R.random()
        if w < .08: am, aa = 0, 0
        elif w < .55: am, aa = 0, R.choice([2, 3, 5, 8, 13, 20, 33, 47])
        elif w < .75: am, aa = 7, 1                                    # then join
        elif w < .90: am, aa = 7, 0                                    # then end
        else: am, aa = R.randrange(2, 7), R.randrange(12)
        if r < .40: op, lo = 6, (R.randrange(4) << 14 | 1 << 13 if R.random() < .3 else 0) | tgt
        elif r < .62: op, lo = 7, R.randrange(2) << 16 | R.randrange(2) << 9 | tgt
        elif r < .76: op, lo = 15, 1 << 14 | R.randrange(16)           # sig, so the order shows in the records
        elif r < .88:
            c = R.randrange(14); arg = R.choice([0, 1, 2, 3, 8, 9]) if c not in (5, 6, 9, 10) else R.randrange(12)
            op, lo = 3, c << 14 | arg << 9 | tgt
            if am == 0 and aa == 0: aa = R.choice([2, 5, 20])
        else: op, lo = 15, 0
        P.append(op << 28 | am << 25 | aa << 18 | lo)
    return P

def ladder_prog(R):
    """A chain of forks a few levels deep.  Each level forks the next and then joins, waits, cuts or ends;
    the last link cuts, usurps and forks its way back up.  This makes the rare things common: a thread that
    usurps twice, a usurper with children of its own, a freed slot taken by a newcomer that then joins or
    cuts, and an end, a cut or a fork that lands in the same instruction as a join or an end.
    Each level starts with a wait, for the same reason as above."""
    D = R.randrange(2, 6); P = []; fix = []; start = []
    SPIN, CUT, NOP = 6 << 28, 7 << 28, 15 << 28
    def tm(join=.15, end=.1):
        w = R.random()
        if w < join: return 7 << 25 | 1 << 18
        if w < join + end: return 7 << 25
        return 0 if w < join + end + .08 else R.choice([2, 3, 5, 8, 13, 21, 34, 55]) << 18
    pad = lambda: P.append(NOP | R.choice([2, 3, 5, 7, 11, 16, 24]) << 18)
    def spin(level, **kw): fix.append((len(P), level)); P.append(SPIN | tm(**kw))
    for i in range(D):
        start.append(len(P)); pad()
        spin(i + 1, join=.2, end=.15)
        if R.random() < .3: spin(i + 1, join=.2, end=.1)
        for _ in range(R.randrange(0, 3)):
            r = R.random()
            if r < .30: P.append(NOP | 7 << 25 | 1 << 18); pad()                 # join
            elif r < .50: P.append(NOP | R.choice([3, 8, 20, 40]) << 18)         # wait
            elif r < .65: P.append(CUT | R.randrange(2) << 16 | tm())            # cut or usurp
            elif r < .80: P.append(NOP | 1 << 14 | R.randrange(16) | tm(0, 0))   # sig
            else: spin(R.randrange(D + 1), join=.1, end=.1)
        if R.random() < .25: fix.append((len(P), i)); P.append(3 << 28 | R.choice([2, 5, 20]) << 18)   # go round again
        else: P.append(NOP | 7 << 25 | (R.random() < .3) << 18)                  # end, or join then fall through
    start.append(len(P)); pad()
    for _ in range(R.randrange(2, 7)):
        r = R.random()
        if r < .40: P.append(CUT | 1 << 16 | tm(.15, .05))                       # usurp
        elif r < .55: P.append(CUT | tm(.15, .05))
        elif r < .80: spin(R.randrange(D + 1), join=.15, end=.05)
        elif r < .90: P.append(NOP | 1 << 14 | R.randrange(16))
        else: P.append(NOP | R.choice([1, 4, 9]) << 18)
    if R.random() < .3: fix.append((len(P), D)); P.append(3 << 28 | R.choice([1, 3, 9]) << 18)
    else: P.append(NOP | 7 << 25)
    for at, level in fix: P[at] |= start[level]
    return P

def root(prog, sp, R=None):
    # one host-started thread forks the others: host starts are asynchronous, forks are not.
    # It waits between forks, or the children would all start late; one case in five keeps the pile-up.
    b = len(prog); gap = (lambda: 0) if R is None or R.random() < .2 else (lambda: R.choice([6, 9, 14, 22, 35]) << 18)
    return prog + [6 << 28 | gap() | f << 14 | 1 << 13 | pc for pc, f in sp] + [END], [(b, 0)]

def make(seed, cyc=1500):
    R = random.Random(seed); c = Case(seed=R.getrandbits(31))
    c.mem_mode = R.random() < .35; c.both = not c.mem_mode and R.random() < .3
    c.fam = R.random() < .3; ladder = c.fam and R.random() < .5
    prog = ladder_prog(R) if ladder else fam_prog(R, R.choice([6, 10, 16, 30])) if c.fam else \
           rnd_prog(R, R.choice([8, 16, 40]), c.mem_mode, c.both)
    act = R.choice([.01, .05, .2])
    v = 0; c.pins = []
    for _ in range(cyc):
        if R.random() < act: v ^= 1 << R.randrange(12)
        c.pins.append(v)
    sp = [(R.randrange(len(prog)), R.randrange(4)) for _ in range(R.randrange(1, 5))]
    if ladder: sp = [(0, R.randrange(4))]
    elif c.fam: sp = [(3 * R.randrange((len(prog) + 2) // 3), R.randrange(4)) for _ in range(R.randrange(1, 3))]
    c.tx = [[R.randrange(256) for _ in range(R.choice([0, 3, 40]))] for _ in range(4)]
    c.lat = R.choice([5, 8, 8, 11, 11, 14, 14, 16, 16, 16, 16, 16]); c.od = R.getrandbits(16) & 0xff   # a short latency ends a case early
    if c.fam and R.random() < .7: c.lat = 16                           # room for several threads at one instant
    if not c.fam and (len(prog) > 40 or R.random() < .3): sp += [(len(prog) - 7 if len(prog) not in (8, 16, 40) else 0, 0)]
    c.prog, c.spawns = root(prog, sp, R)
    c.t0 = R.choice([0, 0, 4096 - R.randrange(1400), 65536 - R.randrange(1400), 5 * 65536 + 12288 - R.randrange(1400)])
    c.det = R.random() < .5; c.mark = R.random() < .5
    c.mem = [R.getrandbits(16) for _ in range(1024)]
    if R.random() < .7: c.init = [R.getrandbits(16) for _ in range(32)] + [R.getrandbits(32) for _ in range(8)]
    if not c.mem_mode:
        c.maska = R.choice([0, 0x0fff, 0xffff, R.getrandbits(16)]); c.maskb = R.choice([0, 0xffff, R.getrandbits(16)])
        c.wrap = R.random() < .15; c.split = R.choice([0, 0, 256, 448, 500]); c.post = R.choice([0, 0, 1, 2, R.randrange(40)])
        if c.both: c.split = R.choice([256, 448])
    return c

def campaign(n, seed, cyc=1500, verbose=True):
    sim = Sim(); st = collections.Counter(); cov = collections.Counter()
    for i in range(n):
        c = make(f'{seed}/{i}', cyc)
        try: err, g, end = compare(sim, c, st)
        except Livelock: st['zero-time loop'] += 1; continue
        st['overran' if end < cyc - 24 else 'full length'] += 1; st['instructions'] += g.steps
        if c.fam: st['family programs'] += 1; st['family instructions'] += g.steps
        st['cycles compared'] += max(0, end); st['forks failed'] += g.spinfail
        cov.update(g.cov)
        if err:
            print(f'MISMATCH seed {seed}/{i} lat {c.lat} {"memory" if c.mem_mode else "both" if c.both else "trace"}{" family" if c.fam else ""}: {err}'); return False
    if verbose: print(dict(st)); print('executed:', ' '.join(f'{k}:{v}' for k, v in sorted(cov.items())))
    return True

def one(name):
    """Rerun one case by the name a failure printed, such as 51702992285/10060, and list its program.
    The same name gives the same case only with the generator of the same commit."""
    c = make(name); err, g, end = compare(Sim(), c)
    print(f'lat {c.lat}  start {c.t0}  {"memory" if c.mem_mode else "both" if c.both else "trace"}{" family" if c.fam else ""}  host starts {c.spawns}')
    for i, w in enumerate(c.prog): print(f'{i:3d}: {w:08x}')
    print(f'compared {end} cycles, {g.steps} instructions:', err or 'equal')
    return not err

if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'one': sys.exit(not one(sys.argv[2]))
    ok = campaign(int(sys.argv[1]) if len(sys.argv) > 1 else 300, sys.argv[2] if len(sys.argv) > 2 else 'a'); sys.exit(not ok)
