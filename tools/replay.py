#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay a recorded session in the reference model.

The chip's behaviour depends only on its program, its pins, when threads were
started and what they found in the host FIFOs.  With the trace memory recording
those (pins, starts, and the FIFO mode), a run on the chip can be repeated
exactly in the model, off line: same thread records, same pin drive, cycle
for cycle.  Then every register and every instruction of that run can be
inspected, which the chip itself cannot offer.

    session = Session(words, records, lat=10)       # program and decoded trace
    session.run()                                    # raises Mismatch if the model disagrees with the chip
    session.log                                      # every instruction executed: (time, thread, pc, word)
"""
import bisect, collections, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from golden import Golden
from tape import PINS, DRIVE, EVENT, describe

class Mismatch(Exception): pass

class Session:
    def __init__(s, prog, records, lat=10, od=0, mem=None, mark=True, pin_mask=0xffff, drive_mask=0xffff):
        """records: (time, kind, data) as tape.decode gives them, in any order; all with a time."""
        s.prog, s.lat, s.od, s.mem, s.mark = prog, lat, od, mem, mark
        s.pin_mask, s.drive_mask = pin_mask, drive_mask
        recs = [r for r in records if r[0] is not None]
        s.pins = sorted((r for r in recs if r[1] == PINS), key=lambda r: r[0])
        s.drive = sorted((r for r in recs if r[1] == DRIVE), key=lambda r: r[0])
        s.starts = collections.defaultdict(list)
        for t, k, d in recs:
            if k == EVENT and d >> 13 == 1: s.starts[t].append((d & 511, d >> 9 & 3))
        s.obs = [[(t, d) for t, k, d in recs if k == 12 + c] for c in range(4)]
        # what threads wrote down, in the order they did
        s.thread = [r for r in recs if r[1] >= 4 or (r[1] == EVENT and d_sub(r) != 1)]
        if not s.pins: raise ValueError('the trace has no pin records: record the pins the program reads')
        s.t0 = min([s.pins[0][0]] + list(s.starts)); s.t1 = max(r[0] for r in recs)
        s.log = []

    def level(s, T):
        """Pins as threads saw them at time T."""
        i = bisect.bisect_right(s.pins, (T, 99, 0)) - 1
        return s.pins[i][2] if i >= 0 else s.pins[0][2]

    def run(s, upto=None, check=True):
        g = s.model = Golden(s.prog, s.lat, s.od, det=True, mark=s.mark, mem=s.mem, obs=s.obs)
        step = g.step
        def logged(k, T):
            h = g.th[k]; s.log.append((T, k, h.pc, g.prog[h.pc])); return step(k, T)
        g.step = logged
        end = (upto or s.t1) + 1; po = {}; wv = {}
        for T, o, oe, vv in g.run_until(s.t0 - 1, end + 2, s.level, s.starts):
            po[T] = ((o & oe) >> 8 & 0x3f) << 8 | oe & 0xff; wv[T] = vv
        if not check: return g
        want = [r for r in s.thread if r[0] < end]; got = [r for r in g.recs if r[0] < end]
        got = [r for r in got if r[1] < 12 or True]
        if got != want:
            k = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
            raise Mismatch(f'thread record {k}: model {got[k:k+1]} chip {want[k:k+1]}\n  model: ' +
                           '; '.join(describe(r) for r in got[k:k+2]) + '\n  chip:  ' + '; '.join(describe(r) for r in want[k:k+2]))
        # what the chip drove: a drive record at time t shows the pins of model time t - 4
        # and the internal wires of model time t - 2
        for t, _, d in s.drive:
            if t - 4 not in po or t - 2 not in wv or t >= end: continue
            ref = (wv[t - 2] & 3) << 14 | po[t - 4]
            if (d ^ ref) & s.drive_mask: raise Mismatch(f'at {t} the chip drove {d:#06x}, the model {ref:#06x}')
        return g

def d_sub(r): return r[2] >> 13
