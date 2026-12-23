# SPDX-License-Identifier: Apache-2.0
"""Host driver and pin helpers for the cocotb tests. Everything goes through the chip's pins."""
import os, sys
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ClockCycles
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../tools'))
from moasm import Asm
FW = os.path.join(os.path.dirname(__file__), '../fw')

class Chip:
    """ui[7]=CSn ui[6]=MOSI ui[5]=SCK uo[7]=MISO.  Protocol pins: uio[7:0], ui[4:0] = pins 8-12, uo[5:0] = pins 8-13."""
    def __init__(s, dut): s.d = dut; s.ui = 0x80 | 0x1f; s.ext = 0xff; s.exten = 0x00; s.busy = False; s.hooks = []
    async def start(s, lat=10, od=0):
        d = s.d; d.ena.value = 1; d.ui_in.value = s.ui; d.uio_in.value = 0xff; d.rst_n.value = 0
        import cocotb
        cocotb.start_soon(Clock(d.clk, 16666, 'ps').start())
        await ClockCycles(d.clk, 5); await FallingEdge(d.clk); d.rst_n.value = 1; await ClockCycles(d.clk, 3)
        cocotb.start_soon(s._pads())
        await s.wr(1, [lat]); await s.wr(2, [od])
    async def _pads(s):
        """Every pad has a pull-up. A chip-driven or externally driven 0 wins (wired-AND)."""
        d = s.d; s.cyc = 0
        while True:
            await FallingEdge(d.clk)
            o, oe = int(d.uio_out.value), int(d.uio_oe.value)
            s.chip = (o | ~oe) & 0xff
            s.uo = int(d.uo_out.value)
            if os.environ.get('LATE') and int(d.user_project.core.ev_late.value): print('LATE at', s.cyc, s.trail[-8:])
            if os.environ.get('LATE'):
                k = d.user_project.core; s.trail = getattr(s, 'trail', [])[-30:]
                if int(k.xv.value): s.trail.append((s.cyc, int(k.xth.value), hex(int(k.xpc.value)), int(k.lag.value)))
            for h in s.hooks: h()
            s.bus = s.chip & (s.ext | ~s.exten) & 0xff
            d.uio_in.value = s.bus; d.ui_in.value = s.ui; s.cyc += 1
    def set_ui(s, k, v): s.ui = s.ui & ~(1 << k) | (v << k)
    def drive(s, k, v):
        """v = 0, 1 or None (release)"""
        if v is None: s.exten &= ~(1 << k)
        else: s.exten |= 1 << k; s.ext = s.ext & ~(1 << k) | v << k
    def pin(s, k): return s.bus >> k & 1
    async def clk(s, n=1):
        for _ in range(n): await FallingEdge(s.d.clk)
    async def xfer(s, data, half=5):
        while s.busy: await s.clk()
        s.busy = True; s.set_ui(7, 0); await s.clk(half); r = []
        for b in data:
            x = 0
            for i in range(7, -1, -1):
                s.set_ui(6, b >> i & 1); await s.clk(half)
                x = x << 1 | (int(s.d.uo_out.value) >> 7 & 1); s.set_ui(5, 1); await s.clk(half); s.set_ui(5, 0)
            r.append(x)
        await s.clk(half); s.set_ui(7, 1); await s.clk(half); s.busy = False
        return r
    async def wr(s, a, data): await s.xfer([0x80 | a] + list(data))
    async def rd(s, a, n=1): return (await s.xfer([a] + [0] * n))[1:]
    async def load(s, name, at=0, **defs):
        with open(f'{FW}/{name}.s') as f: p = Asm(f.read(), origin=at, defs=defs)
        await s.wr(8, [at >> 8, at & 255] + [b for w in p.words for b in w.to_bytes(4, 'big')])
        return p.labels
    async def go(s, pc, frame=0): await s.wr(4, [frame << 1 | pc >> 8, pc & 255])
    async def send(s, ch, data): await s.wr(0x10 + ch, data)
    async def recv(s, ch, n, timeout=200000):
        out = []; t0 = s.cyc
        while len(out) < n:
            k = (await s.rd(0x18 + ch))[0]
            if k: out += await s.rd(0x10 + ch, min(k, n - len(out)))
            elif s.cyc - t0 > timeout: raise AssertionError(f'channel {ch}: got {bytes(out).hex()} waiting for {n} bytes; flags {(await s.rd(1))[0]:02x}')
        return out
    async def flags(s): return (await s.rd(1))[0]
