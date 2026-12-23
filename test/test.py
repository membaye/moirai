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
    assert (await c.rd(0))[0] == 0x4D
    assert await c.flags() == 0
    assert (await c.rd(0x1c)) == [16]
    await c.send(2, [1, 2, 3]); assert (await c.rd(0x1e)) == [13]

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
        await c.wr(0, [1]); L = await c.load('spi', A=A, B=B, IDLE=IDLE, HALF=12); await c.go(L['spi']); await c.clk(60)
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
    await c.wr(0, [1]); await c.go(L['ctrl']); await c.clk(50)
    await c.send(0, [2, 0xA0, 0x55]); assert await c.recv(0, 1) == [2]
    assert (await c.flags()) & 0xE0 == 0

def fcs(d): return zlib.crc32(bytes(d)).to_bytes(4, 'little')

@cocotb.test()
async def ethernet_10base_t(dut):
    c = Chip(dut); await c.start(lat=16); L = await c.load('eth'); R = random.Random(5)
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
    short = [R.randrange(256) for _ in range(10)]; good = short + list(fcs(short))
    await line(good); assert await c.recv(1, 14) == good; assert (await c.flags()) & 0xEF == 1
    await c.wr(0, [2]); bad = list(good); bad[3] ^= 4
    await line(bad); assert await c.recv(1, 14) == bad; assert (await c.flags()) & 0xEF == 2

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
        await c.wr(0, [3]); c.set_ui(0, 1)
        L = await c.load('autobaud', **{f'H{i}': h for i, h in enumerate(H)}); await c.go(L['judge']); await c.clk(300)
        await uart_send(c, 0, text[:14], H[k]); n = [(await c.rd(0x18 + i))[0] for i in range(4)]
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
