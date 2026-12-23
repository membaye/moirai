#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Moirai assembler.   python3 tools/moasm.py prog.s [-o prog.hex] [-l]

One instruction per line:   op operands   [advance]   [loopN]
Advance (what happens to this thread's logical time after the effect):
   (none)          stay at the same instant
   #n  #rN  #rN/2  #rN/4  #rN*1.5
   @pos p  @neg p  @any p     next edge strictly after now
   @hi p   @lo p              level, now or later
   end                        thread finishes
   join                       wait until every descendant has finished
loop0 / loop1 / loop3: if the loop counter (setn) is not spent, repeat from
this instruction / the one before / three before.

Wide I/O moves 2, 4, 8 or 16 bits between a register and adjacent pins:
   outw pin, r, width [msb] [hold]     inw pin, r, width [msb] [hold]     relw pin, width
Data memory, 1024 halves of 16 bits, one pointer per frame:
   seek r      tget r      tput r
Trace:  push r, ch [, hi]   pushw r, ch   sig n   freeze   arm
"""
import re, sys, argparse

OPS = dict(pin=0, out=1, **{'in': 2}, br=3, alu=4, ldi=5, spin=6, cut=7, usurp=7,
           pop=8, push=8, setn=9, sys=10, outc=11, inc=12, outs=13, wio=14, misc=15)
MISC = dict(seek=2, tget=3, tput=4)
CONDS = dict(jmp=0, jz=1, jnz=2, jb0=3, djnz=4, jhi=5, jlo=6, jt=7, jnt=8, jrun=9,
             jnrun=10, jneg=11, jempty=12, call=13, jr=14, jlast=15)
ALU = dict(mov=0, add=1, sub=2, xand=3, xor_=5, shl=6, shr=7, since=8, teq=9, tlt=10,
           tbit=11, swap=12, crchi=13, crclo=14, par=15)
ALU.update({'and': 3, 'or': 4, 'xor': 5}); del ALU['xand'], ALU['xor_']
SYS = dict(crc0=0, crc1=1, polyh=2, polyl=3, line=4, pinx=5, frame=6, sett=7)
FL = dict(msb=6, inv=5, hold=4, pair=3, nrzi=2, crc=1, run=0)
VAL = {'0': 0, '1': 1, 'z': 2}

class AsmError(Exception): pass

class Asm:
    def __init__(s, text, origin=0, defs=None):
        s.sym = dict(defs or {}); s.words = []; s.lines = []; s.labels = {}
        src = []
        pc = origin
        for ln, raw in enumerate(text.splitlines(), 1):
            t = re.split(r'//|;', raw)[0].strip()
            while (m := re.match(r'(\w+):\s*', t)):
                if m[1] in s.labels: raise AsmError(f'line {ln}: label {m[1]} repeated')
                s.labels[m[1]] = pc; t = t[m.end():]
            if not t: continue
            if (m := re.match(r'\.(?:equ|pin)\s+(\w+)\s*[, ]\s*(\S+)$', t)):
                if m[1] not in (defs or {}): s.sym[m[1]] = m[2] if re.fullmatch(r'[rg]\d', m[2]) else s.num(m[2])
                continue
            src.append((ln, raw.rstrip(), t)); pc += 1
        s.origin = origin
        for i, (ln, raw, t) in enumerate(src):
            try: w = s.enc(t)
            except (AsmError, ValueError, KeyError, IndexError) as e:
                raise AsmError(f'line {ln}: {raw.strip()!r}: {e}') from None
            s.words.append(w); s.lines.append((origin + i, w, raw))
        if pc > 512: raise AsmError('program does not fit in 512 words')

    def num(s, x, lim=None):
        x = x.strip()
        v = s.sym[x] if x in s.sym else s.labels[x] if x in s.labels else int(x, 0)
        if lim is not None and not 0 <= v < lim: raise AsmError(f'{x} out of range 0..{lim-1}')
        return v
    def reg(s, x):
        x = x.strip(); x = s.sym.get(x, x)
        m = re.fullmatch(r'([rg])(\d+)', str(x))
        if not m or int(m[2]) > 7: raise AsmError(f'bad register {x}')
        return int(m[2]) + (8 if m[1] == 'g' else 0)

    def enc(s, t):
        lb = 0
        if (m := re.search(r'\bloop([013])$', t)):
            lb = {'0': 1, '1': 2, '3': 3}[m[1]]; t = t[:m.start()].strip()
        am = aa = 0
        if (m := re.search(r'#\s*r(\d)(/2|/4|\*1\.5)?$', t)) or (m := re.search(r'#\s*g(\d)(/2|/4|\*1\.5)?$', t)):
            am = 1; aa = int(m[1]) + (8 if '#g' in m[0].replace(' ', '') else 0)
            aa |= {None: 0, '/2': 1, '/4': 2, '*1.5': 3}[m[2]] << 4
            t = t[:m.start()].strip()
        elif (m := re.search(r'#\s*(\w+)$', t)):
            aa = s.num(m[1], 128); t = t[:m.start()].strip()
        elif (m := re.search(r'@(pos|neg|any|hi|lo)\s+(\w+)$', t)):
            am = dict(pos=2, neg=3, any=4, hi=5, lo=6)[m[1]]; aa = s.num(m[2], 32); t = t[:m.start()].strip()
        elif (m := re.search(r'\b(end|join)$', t)):
            am = 7; aa = int(m[1] == 'join'); t = t[:m.start()].strip()
        p = t.split(None, 1); op = p[0] if p else 'nop'
        a = [x.strip() for x in p[1].split(',')] if len(p) > 1 else []
        adv = am << 25 | aa << 18
        if lb and op == 'nop': return adv | lb << 16 | 3 << 12 | 3 << 5      # a pin write that writes nothing
        if lb and op not in ('pin', 'out', 'in', 'outc', 'inc', 'outs', 'outw', 'inw'): raise AsmError('loop not allowed here')
        base = lambda o: o << 28 | adv | lb << 16
        if op == 'nop': return base(15)
        if op == 'pin':
            f = []
            for x in a:
                n, v = x.split('='); v = v.strip(); v = VAL[v] if v in VAL else s.num(v, 3); f.append(v << 5 | s.num(n, 32))
            if not 1 <= len(f) <= 2: raise AsmError('pin takes one or two assignments')
            f += [3 << 5] * (2 - len(f))
            return base(0) | f[1] << 7 | f[0]
        if op in ('out', 'in', 'outc', 'inc', 'outs'):
            w = base(OPS[op]) | s.num(a[0], 32) << 11; rest = a[1:]
            if op in ('out', 'in'): w |= s.reg(rest.pop(0)) << 7
            for f in ' '.join(rest).split(): w |= 1 << FL[f]
            return w
        if op in ('outw', 'inw', 'relw'):
            w = base(14) | s.num(a[0], 32) << 11
            if op == 'relw': wd = a[1]; fl = ''; w |= 1 << 1 | 1 << 4
            else: w |= s.reg(a[1]) << 7; wd, *rest = a[2].split(); fl = ' '.join(rest + a[3:])
            try: w |= {2: 0, 4: 1, 8: 2, 16: 3}[s.num(wd)] << 2
            except KeyError: raise AsmError('width must be 2, 4, 8 or 16') from None
            for f in fl.split(): w |= 1 << dict(msb=6, hold=4)[f]
            return w | (op == 'inw') << 5
        if op in MISC: return base(15) | MISC[op] << 14 | s.reg(a[0]) << 10
        if op in ('freeze', 'arm'): return base(15) | 5 << 14 | (1 if op == 'freeze' else 2)
        if op == 'ldi':
            if am or aa: raise AsmError('ldi cannot advance time')
            return 5 << 28 | s.reg(a[0]) << 24 | (s.num(a[1]) & 0xffff)
        if op in CONDS:
            c = CONDS[op]; w = base(3) | c << 14
            if op in ('jz', 'jnz', 'jb0', 'djnz', 'jneg', 'call', 'jr'): w |= s.reg(a.pop(0)) << 9
            elif op in ('jhi', 'jlo'): w |= s.num(a.pop(0), 32) << 9
            elif op in ('jrun', 'jnrun'):
                x = a.pop(0); w |= (int(x[0]) | (8 if x.endswith('h') else 0)) << 9
            elif op == 'jempty': w |= s.num(a.pop(0), 4) << 9
            if op != 'jr': w |= s.num(a[0], 512)
            return w
        if op in ALU:
            w = base(4) | ALU[op] << 14 | s.reg(a[0]) << 10
            x = a[1] if len(a) > 1 else '0'
            try: r = s.reg(x)
            except AsmError: return w | 1 << 9 | s.num(x, 512)
            if am == 1 and (aa & 15) != r: raise AsmError('register source and register delay must match')
            return w | r
        if op == 'spin':
            w = base(6) | s.num(a[0], 512)
            if len(a) > 1: w |= 1 << 13 | s.num(a[1], 4) << 14
            return w
        if op in ('cut', 'usurp'):
            w = base(7) | (op == 'usurp') << 16
            if a: w |= 1 << 9 | s.num(a[0], 512)
            return w
        if op in ('pop', 'push', 'pushw'):
            w = base(8) | s.reg(a[0]) << 12 | s.num(a[1], 4) << 10
            if op != 'pop': w |= 1 << 17 | ('hi' in a[2:]) << 16 | (op == 'pushw') << 9
            else: w |= ('try' in a[2:]) << 8
            return w
        if op == 'setn':
            try: return base(9) | 1 << 5 | s.reg(a[0]) << 10
            except AsmError:
                v = s.num(a[0], 33); return base(9) | v & 31
        if op in SYS:
            w = base(10) | SYS[op] << 14
            if op in ('polyh', 'polyl'): return w | s.reg(a[0]) << 10
            return w | (s.num(a[0], 32) if a else 0)
        if op == 'sig': return base(15) | 1 << 14 | s.num(a[0], 16)
        raise AsmError(f'unknown instruction {op}')

def chains(words, origin=0):
    """Longest run of cycles each entry point can spend at one instant.

    A thread's first instruction runs three cycles after its logical time, each
    further one a cycle later, plus one for a branch the chip predicts wrongly.
    So a lone thread that starts the instant on time needs latency >= 3 + chain.
    Returns {pc: (cycles, cycles up to the last pin write)} for every place a
    thread can resume. Raises on a loop that never lets time pass."""
    n = len(words); at = lambda pc: words[pc - origin] if 0 <= pc - origin < n else None
    starts = set(); edges = {}
    rets = [pc + 1 for pc in range(origin, origin + n) if at(pc) >> 28 == 3 and at(pc) >> 14 & 15 == 13]
    SH = (0, 1, 2, 11, 12, 13, 14)                  # instructions with a loop field
    for pc in range(origin, origin + n):
        w = at(pc); op = w >> 28; am = 0 if op == 5 else w >> 25 & 7; aa = 0 if op == 5 else w >> 18 & 127
        nx = [pc + 1]
        lb = w >> 16 & 3 if op in SH else 0
        if lb: nx.append(pc - (0, 0, 1, 3)[lb])
        if op == 3:
            c = w >> 14 & 15; nx = rets if c == 14 else [w & 511] if c in (0, 13) else nx + [w & 511]
        if op == 7 and w >> 9 & 1: nx = [w & 511]
        if op == 6: starts.add(w & 511)
        nx = [x for x in nx if at(x) is not None]
        if am == 0 and aa == 0: edges[pc] = nx
        elif am == 7 and not aa & 1: edges[pc] = []
        else: edges[pc] = []; starts.update(nx)
        if op == 8 and not w >> 17 & 1 and not w >> 8 & 1: starts.add(pc)       # a blocked POP resumes here
    memo = {}
    def go(pc, stack=()):
        if pc in stack: raise AsmError(f'zero-time loop through {pc:#x}')
        if pc not in memo:
            w = at(pc); op = w >> 28; c = w >> 14 & 15; tgt = w & 511; guess = pc + 1
            if op == 3 and c != 14 and (c in (0, 13) or tgt <= pc): guess = tgt
            if op == 7 and w >> 9 & 1: guess = tgt
            if op in SH and w >> 16 & 3: guess = pc - (0, 0, 1, 3)[w >> 16 & 3]
            r = [(a + (x != guess), b and b + (x != guess)) for x in edges[pc] for a, b in [go(x, stack + (pc,))]]
            wr = at(pc) >> 28 in (0, 1, 11, 13) or (at(pc) >> 28 == 14 and not at(pc) >> 5 & 1)
            memo[pc] = (1 + max([x[0] for x in r], default=0), max([1 + x[1] for x in r if x[1]] + [int(wr)]))
        return memo[pc]
    return {pc: go(pc) for pc in sorted(starts | {origin})}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('src'); ap.add_argument('-o'); ap.add_argument('-l', action='store_true')
    a = ap.parse_args()
    try: p = Asm(open(a.src).read())
    except AsmError as e: sys.exit(f'{a.src}: {e}')
    if a.o: open(a.o, 'w').write(''.join(f'{w:08x}\n' for w in p.words))
    if a.l or not a.o:
        for pc, w, raw in p.lines: print(f'{pc:03x}  {w:08x}  {raw}')
        c = chains(p.words); k = max(c, key=lambda x: c[x][1])
        print(f'// {len(p.words)} words.  Alone, needs latency >= {c[k][1] + 3} (set by the path resuming at {k:#x})')
if __name__ == '__main__': main()
