# SPDX-License-Identifier: Apache-2.0
"""The trace ring: record format, decoding, and a VCD writer.

A record is 32 bits: kind[31:28], time[27:16], data[15:0].  Time is the low
12 bits of a 40-bit cycle count; a kind-2 record carries the upper 28 bits
for the records that follow it.
"""
PINS, DRIVE, EPOCH, EVENT = 0, 1, 2, 3          # then 4+c byte, 8+c word, 12+c FIFO seen, on channel c

def decode(words):
    """Ring contents in write order -> [(time, kind, data)].  Time is None until the first epoch."""
    ep = None; out = []
    for w in words:
        kind = w >> 28
        if kind == EPOCH: ep = w & 0x0fffffff; continue
        out.append((None if ep is None else ep << 12 | (w >> 16 & 0xfff), kind, w & 0xffff))
    return out

def describe(rec):
    """One record as text."""
    t, kind, d = rec; ts = '       ?' if t is None else f'{t:8d}'
    if kind == PINS:  return f'{ts}  pins   uio={d & 255:08b} ui={d >> 8:08b}'
    if kind == DRIVE: return f'{ts}  drive  oe={d & 255:08b} uo={d >> 8 & 63:06b} wires={d >> 14:02b}'
    if kind == EVENT:
        sub = d >> 13
        if sub == 0: return f'{ts}  sig    {d >> 9 & 15} at pc {d & 511:#05x}'
        if sub == 1: return f'{ts}  start  pc {d & 511:#05x} frame {d >> 9 & 3}'
        if sub == 2: return f'{ts}  freeze by thread {d >> 9 & 15} at pc {d & 511:#05x}'
        return f'{ts}  event  {d:#06x}'
    if kind < 8:  return f'{ts}  ch{kind - 4}     {d & 255:02x}'
    if kind < 12: return f'{ts}  ch{kind - 8}     {d:04x}'
    return f"{ts}  fifo{kind - 12}  " + ('seen empty' if d >> 8 == 1 else 'seen ready' if d >> 8 == 2 else f'pop {d & 255:02x}')

def to_vcd(recs, path, period_ps=16667, names=None):
    """Write the pin and drive records as a VCD file, with pushed bytes and marks as text-like buses."""
    names = names or {}
    recs = sorted((r for r in recs if r[0] is not None), key=lambda r: r[0])
    sigs = [(f'uio{i}', 0, i) for i in range(8)] + [(f'ui{i}', 0, 8 + i) for i in range(8)] + \
           [(f'uio_oe{i}', 1, i) for i in range(8)] + [(f'uo{i}', 1, 8 + i) for i in range(6)] + [(f'wire{i}', 1, 14 + i) for i in range(2)]
    ids = {}
    with open(path, 'w') as f:
        f.write('$timescale 1ps $end\n$scope module moirai $end\n')
        for n, (name, kind, bit) in enumerate(sigs):
            ids[(kind, bit)] = chr(33 + n); f.write(f'$var wire 1 {chr(33 + n)} {names.get(name, name)} $end\n')
        for c in range(4): f.write(f'$var wire 16 {chr(80 + c)} ch{c} $end\n')
        f.write('$var wire 4 Z sig $end\n$upscope $end\n$enddefinitions $end\n')
        last = {}; t0 = recs[0][0] if recs else 0
        for t, kind, d in recs:
            f.write(f'#{(t - t0) * period_ps}\n')
            if kind in (PINS, DRIVE):
                for (k, bit), ident in ids.items():
                    if k == kind and last.get((k, bit)) != (d >> bit & 1):
                        last[(k, bit)] = d >> bit & 1; f.write(f'{d >> bit & 1}{ident}\n')
            elif 4 <= kind < 12: f.write(f'b{d:016b} {chr(80 + (kind & 3))}\n')
            elif kind == EVENT and d >> 13 == 0: f.write(f'b{d >> 9 & 15:04b} Z\n')
