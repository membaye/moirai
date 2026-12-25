# SPDX-License-Identifier: Apache-2.0
"""Protocol tests at the chip's pins. The far end of every link is a separate
Python model written from the protocol's rules, not from the firmware."""
import random, zlib, cocotb
from host import Chip
LATE, SPINFAIL, OVF = 0x80, 0x40, 0x20

async def uart_send(c, pin, data, bit):
    for b in data:
        for v in [0] + [b >> i & 1 for i in range(8)] + [1]:
            c.set_ui(pin, v); await c.clk(bit)
async def uart_recv(c, get, n, bit):
    out = []
    while len(out) < n:
        while get(): await c.clk()
        await c.clk(bit // 2); assert get() == 0; v = 0
        for i in range(8): await c.clk(bit); v |= get() << i
        await c.clk(bit); assert get() == 1, 'framing'; out.append(v)
    return out

@cocotb.test()
async def host_port(dut):
    c = Chip(dut); await c.start()
    assert (await c.rd(0))[0] == 0x4E
    assert await c.flags() == 0
    depth = (await c.rd(0x1c))[0]; assert depth in (8, 16)        # 16 unless built with MOIRAI_FIFO_AW=3
    await c.send(2, [1, 2, 3]); assert (await c.rd(0x1e)) == [depth - 3]

@cocotb.test()
async def uart_full_duplex(dut):
    c = Chip(dut); await c.start(); L = await c.load('uart', BIT=26)       # 2.3 Mbaud
    await c.go(L['uart']); await c.clk(100)
    a, b = b'Clotho spins', b'Atropos cuts'
    t = cocotb.start_soon(uart_recv(c, lambda: c.uo & 1, len(a), 26)); await c.send(0, a)
    await uart_send(c, 0, b, 26)
    assert bytes(await t) == a
    assert bytes(await c.recv(0, len(b))) == b; assert await c.flags() == 0x10

@cocotb.test()
async def spi_all_modes(dut):
    c = Chip(dut); await c.start(lat=11); R = random.Random(1)
    for mode, (A, B, IDLE) in enumerate([(0, 1, 0), (1, 0, 0), (1, 0, 1), (0, 1, 1)]):
        cpha = mode & 1; cpol = mode >> 1
        await c.kill(); L = await c.load('spi', A=A, B=B, IDLE=IDLE, HALF=12); await c.go(L['spi']); await c.clk(60)
        reply = [R.randrange(256) for _ in range(5)]; tx = [R.randrange(256) for _ in range(5)]
        got = []; st = dict(p=(cpol, 1), n=0, sh=0)
        bits = [b >> i & 1 for b in reply for i in range(7, -1, -1)]
        def dev():
            sck, cs, mosi = c.chip & 1, c.chip >> 3 & 1, c.chip >> 1 & 1; p, pcs = st['p']; st['p'] = (sck, cs)
            if cs: c.drive(2, None); return
            if pcs and not cpha: c.drive(2, bits[0])
            if sck != p:
                if (sck != cpol) != bool(cpha):                             # sampling edge
                    st['sh'] = st['sh'] << 1 & 255 | mosi; st['n'] += 1
                    if st['n'] % 8 == 0: got.append(st['sh'])
                elif st['n'] < 40: c.drive(2, bits[st['n']])
        c.hooks = [dev]
        await c.send(0, [5] + tx); r = await c.recv(0, 5); await c.clk(80)
        assert got == tx and r == reply, (mode, got, tx, r, reply); c.hooks = []
    assert (await c.flags()) & 0xE0 == 0

@cocotb.test()
async def spi_target(dut):
    c = Chip(dut); await c.start(lat=9); L = await c.load('spi_target'); H = 16
    c.drive(3, 1); c.drive(0, 0); await c.go(L['target']); await c.clk(60)
    async def burst(tx, nbits=None):
        c.drive(3, 0); await c.clk(2 * H); r = 0; k = 0
        for b in tx:
            for i in range(7, -1, -1):
                if nbits is not None and k >= nbits: break
                c.drive(1, b >> i & 1); await c.clk(H); r = r << 1 | c.pin(2); c.drive(0, 1); await c.clk(H); c.drive(0, 0); k += 1
        await c.clk(H); c.drive(3, 1); await c.clk(3 * H); return r
    await c.send(0, [0xDE, 0xAD, 0xBE]); assert await burst([0x12, 0x34, 0x56]) == 0xDEADBE
    assert await c.recv(0, 3) == [0x12, 0x34, 0x56]
    await burst([0xff], nbits=3)                                            # abandoned after three clocks
    await c.send(0, [0x77]); assert await burst([0x9A]) == 0x77             # and it starts clean
    assert await c.recv(0, 1) == [0x9A]
    assert await c.flags() == 0x10

class I2CMaster:
    def __init__(s, c, h): s.c, s.h = c, h
    async def low(s, k): s.c.drive(k, 0); await s.c.clk(s.h)
    async def rel(s, k):
        s.c.drive(k, None)
        await s.c.clk(1)
        while k == 0 and not s.c.pin(0): await s.c.clk()
        await s.c.clk(s.h)
    async def start(s): await s.rel(1); await s.rel(0); await s.low(1); await s.low(0)
    async def stop(s): await s.low(1); await s.rel(0); await s.rel(1)
    async def bit(s, b):
        await (s.rel(1) if b else s.low(1)); await s.rel(0); v = s.c.pin(1); await s.low(0); return v
    async def wr(s, x):
        for i in range(7, -1, -1): await s.bit(x >> i & 1)
        return await s.bit(1)
    async def rd(s, ack):
        v = 0
        for _ in range(8): v = v << 1 | await s.bit(1)
        await s.bit(0 if ack else 1); return v

@cocotb.test()
async def i2c_target(dut):
    c = Chip(dut); await c.start(od=3); L = await c.load('i2c_target'); await c.go(L['target']); m = I2CMaster(c, 30)
    await c.clk(60)
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(0x5A) == 0; assert await m.wr(0xC3) == 0
    await c.send(0, [0x11, 0xF0])
    await m.start(); assert await m.wr(0xA1) == 0                           # repeated START, now reading
    assert await m.rd(True) == 0x11; assert await m.rd(False) == 0xF0; await m.stop()
    await m.start(); assert await m.wr(0x42) == 1; await m.stop()           # someone else's address
    await m.start()                                                        # STOP in the middle of a byte
    for b in (1, 0, 1): await m.bit(b)
    await m.stop()
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(0x99) == 0; await m.stop()
    assert await c.recv(0, 3) == [0x5A, 0xC3, 0x99]
    assert (await c.flags()) & 0xE0 == 0

@cocotb.test()
async def i2c_controller(dut):
    """Against an EEPROM-like device model that stretches the clock."""
    c = Chip(dut); await c.start(od=3, lat=15)
    s = dict(scl=1, sda=1, on=False, n=0, sh=0, st='idle', mem=[], rd=[0x3C, 0x81], hold=0, hang=False, addr=None, out=None)
    def dev():
        bus = c.chip & (c.ext | ~c.exten); scl, sda = bus & 1, bus >> 1 & 1; p, q = s['scl'], s['sda']; s['scl'], s['sda'] = scl, sda
        if s['hold']:
            s['hold'] -= not s['hang']
            if not s['hold']: c.drive(0, None)
        if scl and p and sda != q:
            if sda: s['st'] = 'idle'; c.drive(1, None)
            else: s.update(st='addr', n=0, sh=0)
            return
        if s['st'] == 'idle': return
        if scl and not p:
            if s['n'] < 8: s['sh'] = s['sh'] << 1 & 255 | sda
            elif s['st'] == 'read' and sda: s['st'] = 'end'
            s['n'] += 1
        if p and not scl:
            if s['n'] == 8:
                if s['st'] == 'addr': s['addr'] = s['sh']; ok = s['sh'] >> 1 == 0x50
                elif s['st'] == 'write': s['mem'].append(s['sh']); ok = True
                else: ok = False
                c.drive(1, 0 if ok else None)
                if s['st'] == 'addr' and not ok: s['st'] = 'end'
                c.drive(0, 0); s['hold'] = 90
            elif s['n'] == 9:
                s['n'] = 0; c.drive(1, None)
                if s['st'] == 'addr': s['st'] = 'read' if s['addr'] & 1 else 'write'
            if s['st'] == 'read' and s['n'] < 8:
                if s['n'] == 0: s['out'] = s['rd'].pop(0)
                c.drive(1, None if s['out'] >> (7 - s['n']) & 1 else 0)
    c.hooks = [dev]; L = await c.load('i2c', Q=24, LIMIT=9000); await c.go(L['ctrl']); await c.clk(50)
    await c.send(0, [3, 0xA0, 0x12, 0xEF]); assert await c.recv(0, 1) == [0]; assert s['mem'] == [0x12, 0xEF]
    await c.send(0, [3, 0xA1]); assert await c.recv(0, 3) == [0x3C, 0x81, 0]
    await c.send(0, [2, 0x42]); assert await c.recv(0, 1) == [1]            # nobody home
    s['hang'] = True                                                        # clock held low for good
    await c.kill(); await c.go(L['ctrl']); await c.clk(50)
    await c.send(0, [2, 0xA0, 0x55]); assert await c.recv(0, 1) == [2]
    assert (await c.flags()) & 0xE0 == 0

def fcs(d): return zlib.crc32(bytes(d)).to_bytes(4, 'little')

@cocotb.test()
async def ethernet_10base_t(dut):
    c = Chip(dut); await c.start(lat=16); L = await c.load('eth'); R = random.Random(5)
    await c.trace_setup(split=384)                                          # words 0..383 hold a received frame
    c.set_ui(0, 0); await c.go(L['eth']); await c.clk(80)
    frame = [0xff] * 6 + [2, 0, 0, 0, 0, 1] + [8, 0] + [R.randrange(256) for _ in range(46)]
    wave = []; c.hooks = [lambda: wave.append(c.uo & 3)]
    async def feed():
        await c.xfer([0x90, 0, len(frame)] + frame[:14], half=2); k = 14
        while k < len(frame):
            n = min((await c.rd(0x1c))[0], len(frame) - k)
            if n: await c.xfer([0x90] + frame[k:k+n], half=2); k += n
    await feed(); await c.clk(1200); c.hooks = []
    i = next(k for k, w in enumerate(wave) if w)                            # first driven half bit
    bits = []; i -= 3 if wave[i] == 1 else 0                                # preamble starts with a 1: low, high
    while i + 5 < len(wave):
        a, b = wave[i:i+3], wave[i+3:i+6]
        if len(set(a)) > 1 or len(set(b)) > 1 or a[0] == b[0]: break
        assert {a[0], b[0]} == {1, 2}, 'pair is complementary'; bits.append(int(b[0] == 1)); i += 6
    by = [sum(b << j for j, b in enumerate(bits[k:k+8])) for k in range(0, len(bits) - 7, 8)]
    k = by.index(0xD5); assert k >= 7 and set(by[:k]) == {0x55}, by[:12]
    assert by[k+1:k+1+len(frame)] == frame; assert bytes(by[k+1+len(frame):][:4]) == fcs(frame)
    assert (await c.flags()) & 0xE0 == 0
    # receive: a good frame, then one with a flipped bit
    async def line(data, start=0):
        bs = [b >> j & 1 for b in [0x55] * 7 + [0xD5] + data for j in range(8)]
        for b in bs: c.set_ui(0, 1 - b); await c.clk(3); c.set_ui(0, b); await c.clk(3)
        c.set_ui(0, 1); await c.clk(18); c.set_ui(0, 0); await c.clk(200)
    async def frame_in():
        n = (await c.recv(1, 1, words=True))[0]
        return [x for w in await c.mem_read(0, (n + 3) // 4) for x in w.to_bytes(4, 'little')][:n]
    short = [R.randrange(256) for _ in range(11)]; good = short + list(fcs(short))        # an odd length
    await line(good); assert await frame_in() == good; assert (await c.flags()) & 0xEF == 1
    await c.wr(0, [2]); bad = list(good); bad[3] ^= 4
    await line(bad); assert await frame_in() == bad; assert (await c.flags()) & 0xEF == 2
    import os; n = 300 if os.environ.get('GATES') == 'yes' else 1514                       # gate level: a shorter one, to save an hour
    await c.wr(0, [2]); big = [R.randrange(256) for _ in range(n)]; big += list(fcs(big))      # the largest frame there is
    await line(big); assert await frame_in() == big; assert (await c.flags()) & 0xEF == 1

def usb_bits(data, crc=True):
    """Bits after SYNC, with CRC16 (reference: bitwise, from the USB 2.0 definition) and stuffing."""
    r = 0xffff; body = list(data)
    for b in data[1:]:
        for i in range(8): r = r >> 1 ^ (0xA001 if (r ^ b >> i) & 1 else 0)
    if crc: r ^= 0xffff; body += [r & 255, r >> 8]
    out = []; ones = 0
    for b in [0x80] + body:
        for i in range(8):
            v = b >> i & 1; out.append(v); ones = ones + 1 if v else 0
            if ones == 6: out.append(0); ones = 0
    return out, body

@cocotb.test()
async def usb_low_speed(dut):
    c = Chip(dut); await c.start(lat=16); L = await c.load('usb_ls'); await c.go(L['usb']); c.drive(0, 0); c.drive(1, 1); await c.clk(100)
    pkt = [0xC3, 0x80, 0x06, 0xff, 0xff, 0x3f, 0x00]
    c.drive(0, None); c.drive(1, None); wave = []; c.hooks = [lambda: wave.append(c.chip & 3 if int(dut.uio_oe.value) & 3 == 3 else None)]
    await c.send(0, [len(pkt)] + pkt); await c.clk(40 * 130); c.hooks = []
    w = [x for x in wave if x is not None]; sym = [w[i] for i in range(20, len(w), 40)]
    f = await c.flags(); assert not f & 0xE0, hex(f)
    assert all(len(set(w[i:i+40])) == 1 for i in range(0, len(w), 40))
    bits, _ = usb_bits(pkt); lvl = 2; exp = [2]
    for b in bits: lvl = lvl if b else 3 - lvl; exp.append(lvl)
    assert sym == exp + [0, 0, 2, ], (sym, exp)
    # its own receiver heard it too, through the pads
    _, body = usb_bits(pkt); assert await c.recv(1, len(body)) == body; assert (await c.flags()) & 0xEF == 1
    # receive from a device whose clock is 1.5% off, as low speed allows
    for per in (39.4, 40.6):
        await c.wr(0, [2]); bits, body = usb_bits([0x4B, 0xff, 0x7f, 0x00, 0xfe]); lvl = 2; t = 0.0
        async def put(v):
            nonlocal t
            c.drive(0, v & 1); c.drive(1, v >> 1); t += per; await c.clk(int(t)); t -= int(t)
        await put(2)
        for b in bits: lvl = lvl if b else 3 - lvl; await put(lvl)
        for v in (0, 0, 2, 2, 2): await put(v)
        assert await c.recv(1, len(body)) == body; assert (await c.flags()) & 0xEF == 1

@cocotb.test()
async def autobaud_by_race(dut):
    c = Chip(dut); await c.start(); H = [480, 240, 80, 40]; text = b'The thread is spun, measured and cut.'
    for k in (3, 1, 0, 2):
        await c.kill(); c.set_ui(0, 1)
        L = await c.load('autobaud', **{f'H{i}': h for i, h in enumerate(H)}); await c.go(L['judge']); await c.clk(300)
        await uart_send(c, 0, text[:14], H[k]); await c.poll(); n = [len(c.q[i]) for i in range(4)]
        assert [i for i in range(4) if n[i]] == [k], (k, n)
        got = bytes(await c.recv(k, n[k])); assert text[:14].endswith(got) and len(got) >= 8, got

@cocotb.test()
async def three_at_once(dut):
    """UART, SPI controller and I2C target together, on one shared issue slot."""
    c = Chip(dut); await c.start(lat=15, od=0x30); R = random.Random(9)
    U = await c.load('uart', BIT=52); S = await c.load('spi', at=64, HALF=16, SCK=0, MOSI=1, MISO=2, CS=3)
    I = await c.load('i2c_target', at=128, SCL=4, SDA=5)
    await c.go(U['uart'], 0); await c.go(S['spi'], 1); await c.go(I['target'], 2); await c.clk(80)
    c.hooks = [lambda: c.drive(2, c.chip >> 1 & 1)]                          # SPI wired back to itself
    class M(I2CMaster):
        async def low(s, k): await super().low(k)
    def drive(k, v, f=c.drive): f(k + 4 if k < 2 else k, v)
    class View:                                                             # the same master, on pins 4 and 5
        clk = c.clk
        def drive(s, k, v): c.drive(k + 4, v)
        def pin(s, k): return c.pin(k + 4)
    async def i2c():
        m = I2CMaster(View(), 40); await m.start(); assert await m.wr(0xA0) == 0
        for b in (1, 2, 3, 4): assert await m.wr(b) == 0
        await m.stop()
    msg = bytes(R.randrange(256) for _ in range(8)); t1 = cocotb.start_soon(uart_recv(c, lambda: c.uo & 1, 8, 52)); t2 = cocotb.start_soon(i2c())
    t3 = cocotb.start_soon(uart_send(c, 0, msg[::-1], 52))
    await c.send(0, msg); await c.send(1, [8] + list(msg))
    assert bytes(await t1) == msg; await t2; await t3
    assert bytes(await c.recv(0, 8)) == msg[::-1]; assert bytes(await c.recv(1, 8)) == msg; assert await c.recv(2, 4) == [1, 2, 3, 4]
    assert (await c.flags()) & 0xE0 == 0

@cocotb.test()
async def self_test_on_internal_wires(dut):
    """The unmodified I2C controller talks to the unmodified I2C target inside the chip. No pad moves."""
    c = Chip(dut); await c.start(lat=16); C = await c.load('i2c'); T = await c.load('i2c_target', at=96)
    W = await c.load('on_wires', at=160, A=C['ctrl'], B=T['target'])
    await c.go(W['a'], 1); await c.go(W['b'], 2); await c.clk(100)
    await c.send(1, [4, 0xA0, 0xC1, 0x07, 0x40]); assert await c.recv(1, 1) == [0]; assert await c.recv(2, 3) == [0xC1, 0x07, 0x40]
    await c.send(2, [0xAB, 0xCD]); await c.send(1, [3, 0xA1]); assert await c.recv(1, 3) == [0xAB, 0xCD, 0]
    await c.send(1, [2, 0x20]); assert await c.recv(1, 1) == [1]
    assert int(dut.uio_oe.value) == 0; assert (await c.flags()) & 0xE0 == 0

@cocotb.test()
async def eeprom_emulator(dut):
    """An I2C EEPROM whose contents live in the data memory, with the host looking in from the side."""
    c = Chip(dut); await c.start(od=3, lat=14); L = await c.load('eeprom'); m = I2CMaster(c, 30)
    await c.mem_write(0, [0] * 128)                                          # the 256 bytes, one per half word
    await c.mem_write(8, [0x00BB00AA, 0x00DD00CC])                           # bytes 16..19, put there by the host
    await c.go(L['ee']); await c.clk(60)
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(0x40) == 0
    for b in (0xDE, 0xAD, 0xBE, 0xEF): assert await m.wr(b) == 0
    await m.stop()
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(0x41) == 0           # set the address,
    await m.start(); assert await m.wr(0xA1) == 0                                          # then read on from it
    assert [await m.rd(True), await m.rd(True), await m.rd(False)] == [0xAD, 0xBE, 0xEF]; await m.stop()
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(0x10) == 0
    await m.start(); assert await m.wr(0xA1) == 0
    assert [await m.rd(True), await m.rd(True), await m.rd(True), await m.rd(False)] == [0xAA, 0xBB, 0xCC, 0xDD]; await m.stop()
    await m.start(); assert await m.wr(0x42) == 1; await m.stop()                          # another device's address
    w = await c.mem_read(0x20, 2); assert [w[0] & 255, w[0] >> 16 & 255, w[1] & 255, w[1] >> 16 & 255] == [0xDE, 0xAD, 0xBE, 0xEF]
    assert (await c.flags()) & 0xE0 == 0

def i2c_decode(recs, scl=0, sda=1):
    """I2C bytes from recorded pin levels: [(time of the ninth clock, byte, acknowledged)], and 'S'/'P' marks."""
    out = []; p = None; n = 0; v = 0
    for t, kind, d in recs:
        if kind != 0 or t is None: continue
        c, a = d >> scl & 1, d >> sda & 1
        if p is not None:
            if p[0] and c and p[1] and not a: out.append((t, 'S')); n = 0; v = 0
            elif p[0] and c and not p[1] and a: out.append((t, 'P'))
            elif not p[0] and c:
                if n < 8: v = v << 1 | a; n += 1
                else: out.append((t, v, not a)); n = 0; v = 0
        p = (c, a)
    return out

@cocotb.test()
async def trace_with_a_program_as_trigger(dut):
    """The trace runs as a ring; a twelve-line sniffer thread freezes it when an I2C address gets no answer."""
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../tools')); from tape import to_vcd, describe
    c = Chip(dut); await c.start(od=3, lat=14)
    E = await c.load('eeprom'); S = await c.load('trig_nack', at=96); m = I2CMaster(c, 30)
    await c.mem_write(0, [0x00110022] * 8)
    await c.trace_setup(pins=0x0003, drive=0x0003, wrap=True, mark=True, split=384, post=6)   # a ring of 128 records
    await c.go(E['ee'], 0); await c.go(S['sniff'], 1); await c.clk(60)
    for k in range(6):                                                       # enough traffic to go round the ring
        await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(k) == 0
        await m.start(); assert await m.wr(0xA1) == 0; await m.rd(True); await m.rd(False); await m.stop()
    wp, rp, st = await c.trace_state(); assert st & 0xC == 0, 'still running'
    await m.start(); assert await m.wr(0x84) == 1; await m.stop()             # nobody at 0x42
    await m.start(); assert await m.wr(0xA0) == 0; await m.stop()             # this comes too late to be recorded
    wp, rp, st = await c.trace_state(); assert st & 0x8, 'frozen'
    await c.poll(ack=False); recs = [r for r in c.trace if r[0] is not None]
    assert 90 <= len(recs) <= 127, 'the ring went round: only the last records are left'
    k = next(i for i, r in enumerate(recs) if r[1] == 3 and r[2] >> 13 == 2)   # the freeze mark
    assert len(recs) - 1 - k == 6, 'six records after the trigger'
    assert recs[k - 1][1] == 9 and recs[k - 1][2] == 0x84 and recs[k - 1][0] == recs[k][0]   # a word on channel 1 (frame 1)
    bus = i2c_decode(recs[:k + 1]); last = [x for x in bus if x[1] not in ('S', 'P')][-1]
    assert last[1:] == (0x84, False) and last[0] == recs[k][0], 'the mark carries the time of the ninth clock edge'
    assert [x[1] for x in bus][-3:] == ['P', 'S', 0x84], 'the end of the transfer before it is there too'
    to_vcd(recs, 'trace.vcd', names=dict(uio0='SCL', uio1='SDA'))
    dut._log.info('last records: ' + ' | '.join(describe(r).strip() for r in recs[k - 3:k + 1]))

@cocotb.test()
async def record_on_chip_replay_in_model(dut):
    """Record a session, then run the reference model from the recording: it must do exactly what the chip did."""
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../tools')); from replay import Session
    from moasm import Asm
    c = Chip(dut); await c.start(lat=12)
    # 1. UART, both directions: the model gets the pin edges and what the transmitter found in its FIFO
    with open(f'{os.path.dirname(__file__)}/../fw/uart.s') as f: prog = Asm(f.read(), defs=dict(BIT=26))
    L = await c.load('uart', BIT=26)
    await c.trace_setup(pins=0x0100, drive=0x0100, fifo=True, mark=True)
    await c.go(L['uart']); await c.clk(100)
    a, b = b'spun', b'cut!'
    t = cocotb.start_soon(uart_recv(c, lambda: c.uo & 1, len(a), 26)); await c.send(0, a)
    await uart_send(c, 0, b, 26); assert bytes(await t) == a
    await c.clk(400); await c.poll(); assert bytes(c.q[0]) == b
    s = Session(prog.words, c.trace, lat=12, pin_mask=0x0100, drive_mask=0x0100); s.run()
    assert len([r for r in s.thread if 4 <= r[1] < 8]) == 4 and len(s.obs[0]) == 4 and len(s.drive) > 20
    assert len(s.log) > 100, 'and now every instruction of that run is known'
    # 2. the EEPROM: stores and loads go through the data memory, which the model must end up with too
    await c.kill()
    with open(f'{os.path.dirname(__file__)}/../fw/eeprom.s') as f: prog = Asm(f.read())
    L = await c.load('eeprom'); await c.wr(2, [3]); m = I2CMaster(c, 30)
    await c.mem_write(0, [0x00030002] * 64); mem = [2, 3] * 64 + [0] * 896
    await c.trace_setup(pins=0x0003, drive=0x0003, fifo=True, mark=True, split=256)
    await c.go(L['ee']); await c.clk(60)
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(7) == 0; assert await m.wr(0x99) == 0; await m.stop()
    await m.start(); assert await m.wr(0xA0) == 0; assert await m.wr(6) == 0
    await m.start(); assert await m.wr(0xA1) == 0; assert [await m.rd(True), await m.rd(False)] == [2, 0x99]; await m.stop()
    await c.clk(200); await c.poll()
    s = Session(prog.words, c.trace, lat=12, od=3, mem=mem, pin_mask=3, drive_mask=3); g = s.run()
    chip = [h for w in await c.mem_read(0, 64) for h in (w & 0xffff, w >> 16)]
    assert g.mem[:128] == chip and chip[7] == 0x99, 'same memory in the model as in the chip'
    assert len(s.drive) >= 8

@cocotb.test()
async def quad_spi_flash(dut):
    """Four data lines at once: a fast read (6Bh) from a quad SPI flash model."""
    c = Chip(dut); await c.start(lat=14); L = await c.load('qspi'); R = random.Random(4)
    mem = [R.randrange(256) for _ in range(64)]; st = dict(p=(0, 1), n=0, cmd=0, addr=0)
    def flash():
        sck, cs, io0 = c.chip >> 4 & 1, c.chip >> 5 & 1, c.bus & 1; p, pcs = st['p']; st['p'] = (sck, cs)
        if cs:
            for k in range(4): c.drive(k, None)
            st.update(n=0, cmd=0, addr=0); return
        if sck and not p:
            if st['n'] < 8: st['cmd'] = st['cmd'] << 1 | io0
            elif st['n'] < 32: st['addr'] = st['addr'] << 1 | io0
            st['n'] += 1
        if p and not sck and st['n'] >= 40 and st['cmd'] == 0x6B:
            k = st['n'] - 40; b = mem[(st['addr'] + k // 2) % 64]; nib = b & 15 if k & 1 else b >> 4
            for i in range(4): c.drive(i, nib >> i & 1)
    c.hooks = [flash]; await c.go(L['qspi']); await c.clk(60)
    await c.send(0, [9, 0, 0, 5]); assert await c.recv(0, 9) == mem[5:14]
    await c.clk(100); await c.send(0, [3, 0, 0, 0x3e]); assert await c.recv(0, 3) == [mem[62], mem[63], mem[0]]
    assert (await c.flags()) & 0xE0 == 0

class Tap:
    """A JTAG TAP as IEEE 1149.1 describes it: 4-bit IR, IDCODE and BYPASS."""
    NEXT = dict(TLR=('RTI', 'TLR'), RTI=('RTI', 'SDS'), SDS=('CDR', 'SIS'), CDR=('SDR', 'E1D'), SDR=('SDR', 'E1D'),
                E1D=('PDR', 'UDR'), PDR=('PDR', 'E2D'), E2D=('SDR', 'UDR'), UDR=('RTI', 'SDS'), SIS=('CIR', 'TLR'),
                CIR=('SIR', 'E1I'), SIR=('SIR', 'E1I'), E1I=('PIR', 'UIR'), PIR=('PIR', 'E2I'), E2I=('SIR', 'UIR'), UIR=('RTI', 'SDS'))
    def __init__(s, idcode): s.id = idcode; s.st = 'TLR'; s.ir = 2; s.sh = 0; s.n = 1; s.tdo = 0
    def rise(s, tms, tdi):
        if s.st == 'CDR': s.sh, s.n = (s.id, 32) if s.ir == 2 else (0, 1)
        elif s.st == 'SDR': s.sh = s.sh >> 1 | tdi << s.n - 1
        elif s.st == 'CIR': s.sh, s.n = 1, 4
        elif s.st == 'SIR': s.sh = s.sh >> 1 | tdi << 3
        elif s.st == 'UIR': s.ir = s.sh
        s.st = s.NEXT[s.st][tms]
        if s.st == 'TLR': s.ir = 2
    def fall(s):
        if s.st in ('SDR', 'SIR'): s.tdo = s.sh & 1

@cocotb.test()
async def jtag_controller(dut):
    """Read the IDCODE of a TAP model, then put it in BYPASS and pass a pattern through."""
    c = Chip(dut); await c.start(lat=16); L = await c.load('jtag'); tap = Tap(0x4BA00477); p = [0]
    def dev():
        tck = c.chip & 1
        if tck and not p[0]: tap.rise(c.chip >> 1 & 1, c.chip >> 2 & 1)
        if p[0] and not tck: tap.fall()
        p[0] = tck; c.drive(3, tap.tdo)
    c.hooks = [dev]; await c.go(L['jtag']); await c.clk(60)
    async def shift(n, tms, tdi=0):
        await c.send(0, [n, tms, tdi]); return (await c.recv(0, 1))[0] >> 8 - n
    await shift(5, 0x1f)                                    # reset
    await shift(4, 0b0010)                                  # idle, select DR, capture, shift
    v = 0
    for k in range(4): v |= await shift(8, 0x80 if k == 3 else 0) << 8 * k
    assert v == 0x4BA00477 and tap.st == 'E1D'
    await shift(5, 0b00111)                                 # update, select DR, select IR, capture, shift
    await shift(4, 0b1000, 0xf); assert tap.st == 'E1I'      # BYPASS
    await shift(4, 0b0011)                                  # update IR, select DR, capture, shift
    assert tap.ir == 0xf and tap.st == 'SDR'
    assert await shift(8, 0, 0xA5) == (0xA5 << 1 & 0xff)     # the same bits, one clock late
    assert (await c.flags()) & 0xE0 == 0

@cocotb.test()
async def ps2_host(dut):
    """A PS/2 device model clocks bytes in and out; sending cuts off the receiver."""
    c = Chip(dut); await c.start(od=3, lat=12); L = await c.load('ps2', HOLD=600); H = 40; got = []
    async def clock(v=None):
        if v is not None: c.drive(1, None if v else 0)
        await c.clk(H); c.drive(0, 0); await c.clk(H); c.drive(0, None)
    async def dev_send(b, bad=False):
        par = 1 ^ bin(b).count('1') & 1 ^ bad
        for v in [0] + [b >> i & 1 for i in range(8)] + [par, 1]: await clock(v)
        await c.clk(3 * H)
    async def dev_recv():
        while c.pin(0): await c.clk()                       # the host holds the clock low ...
        while not c.pin(0): await c.clk()                   # ... and lets go, with the data line low
        assert c.pin(1) == 0; v = 0; await c.clk(H)
        for i in range(10):                                 # eight data bits, parity, stop: taken while the clock is low
            c.drive(0, 0); await c.clk(H); c.drive(0, None); await c.clk(H); v |= c.pin(1) << i
        c.drive(1, 0); await clock(); c.drive(1, None); got.append(v)
    await c.go(L['ps2']); await c.clk(60)
    for b in (0xFA, 0x1C, 0x00): await dev_send(b)
    assert await c.recv(0, 3) == [0xFA, 0x1C, 0x00]
    await dev_send(0x55, bad=True); await c.clk(200); assert (await c.flags()) & 0x0f == 1
    t = cocotb.start_soon(dev_recv()); await c.send(0, [0xED]); await t
    assert got[0] & 0xff == 0xED and got[0] >> 8 & 1 == 1 ^ bin(0xED).count('1') & 1 and got[0] >> 9 == 1
    await c.clk(3 * H); await dev_send(0xAB); assert await c.recv(0, 1) == [0xAB]        # and it listens again
    assert (await c.flags()) & 0xE2 == 0
