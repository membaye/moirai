#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Random programs: chip RTL against the ideal reference model, cycle by cycle."""
import random, struct, subprocess, sys, collections, os
sys.path.insert(0, os.path.dirname(__file__))
from golden import Golden, Livelock
SIM = os.path.join(os.path.dirname(__file__), '../sim/obj/core_tb')

class Sim:
    def __init__(s): s.p = subprocess.Popen([SIM], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    def run(s, prog, spawns, pins, lat=8, od=0, tx=None):
        prog = list(prog) + [0xF << 28 | 7 << 25] * (512 - len(prog)); tx = tx or [[]]*4
        w = [len(pins), lat, od, len(spawns)] + prog + [pc | f << 9 for pc, f in spawns]
        for c in tx: w += [len(c)] + list(c)
        s.p.stdin.write(struct.pack(f'<{len(w)+len(pins)}I', *w, *pins)); s.p.stdin.flush()
        rd = lambda n: struct.unpack(f'<{n}I', s.p.stdout.read(4*n))
        over, ne = struct.unpack('<iI', s.p.stdout.read(8)); ev = rd(2*ne); out = rd(len(pins)); rf = rd(32)
        ev = list(zip(ev[::2], ev[1::2]))
        return over, [(t, e >> 8 & 3, e & 255) for e, t in ev if e >> 28 == 1], [(t, e & 511, e >> 9 & 3) for e, t in ev if e >> 28 == 2], out, rf, \
               [(t, e & 15) for e, t in ev if e >> 28 == 3], [[t for e, t in ev if e >> 28 == k] for k in (4, 5, 6)]

def compare(sim, prog, spawns, pins, lat=8, od=0, tx=None):
    over, push, sp, out, rf, sigs, cnt = sim.run(prog, spawns, pins, lat, od, tx)
    end = over - lat - 2 if over >= 0 else len(pins) - 24
    g = Golden(prog, lat, od, tx=tx); d = collections.defaultdict(list)
    for t, pc, f in sp: d[t].append((pc, f))
    ext = lambda T: pins[T-1] if T > 0 else 0
    for T, o, oe in g.run_until(0, end, ext, d):
        if out[T] != (oe << 16 | o): return f'pins differ at cycle {T}: chip {out[T]:08x} model {oe<<16|o:08x}', g, over
    a = [x for x in push if x[0] < end]; b = [x for x in g.pushes if x[0] < end]
    if a != b: return f'pushes differ: chip {a[:6]} model {b[:6]}', g, over
    a = [x for x in sigs if x[0] < end]; b = [x for x in g.sigs if x[0] < end]
    if a != b: return f'signals differ: chip {a[:6]} model {b[:6]}', g, over
    a = [t for t in cnt[0] if t < end]
    if a != [t for t in g.failed if t < end]: return f'failed forks: chip {a} model {g.failed}', g, over
    if over < 0 and (cnt[1] or cnt[2]): return f'spurious late or overflow flag {cnt[1:]}', g, over
    return None, g, over

def rnd_prog(R, n):
    P = []; calm = R.random() < .7
    pinr = lambda: R.choice([0,1,2,3,8,9,16,17,18,19,20,21,22,23] + [R.randrange(32)])
    reg = lambda: R.choice([0,1,2,3,8,9])
    for i in range(n):
        op = R.choices(range(16), [10,10,10,12,8,4,6,5,5,5,5,3,3,3,2,3])[0]
        tgt = R.randrange(n)
        r = R.random()
        if op == 5: P.append(5 << 28 | reg() << 24 | R.choice([R.randrange(4,40), R.randrange(65536)])); continue
        if calm and op in (3,) and r < .5: r = .5
        if r < .30: am, aa = 0, 0
        elif r < .62: am, aa = 0, R.choice([20,33,47,60,90,127] if calm else [1,2,3,5,8,13,20,33,60,127])
        elif r < .72: am, aa = 1, R.randrange(4) << 4 | reg()
        elif r < .93: am, aa = R.randrange(2, 7), pinr() if R.random() < .5 else R.randrange(12)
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
        elif op == 8: lo = R.choice([0, 0, 2, 3]) << 16 | reg() << 12 | R.randrange(4) << 10 | R.randrange(2) << 8
        elif op == 9: lo = R.choice([R.randrange(1, 9), 32 | reg() << 10])
        elif op == 10: lo = R.randrange(8) << 14 | reg() << 10 | (R.choice([0, 1, 16, 20, R.randrange(32)]))
        P.append(op << 28 | am << 25 | aa << 18 | lo)
    # make hidden state visible: export CRCs, flags and registers through the FIFOs
    for _ in range(R.randrange(4)):
        at = R.randrange(len(P)); r = reg()
        P[at:at+2] = [4 << 28 | R.choice([13, 14]) << 14 | r << 10, 8 << 28 | 25 << 18 | R.choice([2, 3]) << 16 | r << 12]
    P = P[:n]
    # a small family tree with a join, to exercise END bookkeeping
    if R.random() < .5:
        b = len(P); kids = R.randrange(1, 5)
        P += [6 << 28 | b + kids + 3 + i % 3 for i in range(kids)]
        P += [15 << 28 | 7 << 25 | 1 << 18, 14 << 28 | R.randrange(16), 3 << 28 | 90 << 18 | b,
              15 << 28 | R.choice([0, 30, 70]) << 18, 15 << 28 | R.choice([20, 50]) << 18, 15 << 28 | 7 << 25]
    return P

def root(prog, sp):
    # one host-started thread forks the others: host starts are asynchronous, forks are not
    b = len(prog)
    return prog + [6 << 28 | f << 14 | 1 << 13 | pc for pc, f in sp] + [15 << 28 | 7 << 25], [(b, 0)]

def campaign(n, seed, cyc=1500, verbose=True):
    sim = Sim(); st = collections.Counter(); cov = collections.Counter()
    for i in range(n):
        R = random.Random(f'{seed}/{i}')
        prog = rnd_prog(R, R.choice([8, 16, 40])); act = R.choice([.01, .05, .2])
        v = 0; pins = []
        for c in range(cyc):
            if R.random() < act: v ^= 1 << R.randrange(12)
            pins.append(v)
        sp = [(R.randrange(len(prog)), R.randrange(4)) for _ in range(R.randrange(1, 5))]
        tx = [[R.randrange(256) for _ in range(R.choice([0, 3, 40]))] for _ in range(4)]
        lat = R.choice([5, 8, 11, 14, 16]); od = R.getrandbits(16) & 0xff
        if len(prog) > 40 or R.random() < .3: sp += [(len(prog) - 7 if len(prog) not in (8, 16, 40) else 0, 0)]
        prog, sp = root(prog, sp)
        try: err, g, over = compare(sim, prog, sp, pins, lat, od, tx)
        except Livelock: st['zero-time loop'] += 1; continue
        st['overran' if over >= 0 else 'full length'] += 1; st['instructions'] += g.steps
        cmpd = (over - lat - 2 if over >= 0 else cyc - 24); st['cycles compared'] += max(0, cmpd); st['pushes'] += len(g.pushes); st['forks failed'] += g.spinfail
        cov.update(g.cov)
        if err:
            print(f'MISMATCH seed {seed}/{i} lat {lat}: {err}'); return False
    if verbose: print(dict(st)); print('executed:', ' '.join(f'{k}:{v}' for k, v in sorted(cov.items())))
    return True
if __name__ == '__main__':
    ok = campaign(int(sys.argv[1]) if len(sys.argv) > 1 else 300, sys.argv[2] if len(sys.argv) > 2 else 'a'); sys.exit(not ok)
