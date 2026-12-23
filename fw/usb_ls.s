// Low-speed USB packets.  ch0 = byte count, PID, payload: SYNC, CRC16 and EOP are added.
// Receive on frame 1: ch1 = PID and payload with CRC16; sig 1 at a good EOP, sig 2 at a bad one.
.pin DP 0
.pin DM 1
usb:    spin rx, 1
        ldi  r7, 40
        ldi  r1, 0x8005
        polyh r1
        ldi  r1, 0
        polyl r1
        pin  DP=z, DM=z  #20
// Bits are launched on their edges and all bookkeeping happens in mid-bit, where
// this thread always is between calls. Edges therefore stay uncrowded.
next:   pop  r5, 0
        and  r5, 0xff
        line 0
        pin  DP=0, DM=1              #r7/2
        ldi  r0, 0x80
        call r6, send
        pop  r0, 0
        call r6, send
        crc1
        djnz r5, data
        jmp  eop
data:   pop  r0, 0
        call r6, send
        djnz r5, data
        ldi  r3, 16
tc:     nop                          #r7/2
        outc DP, inv nrzi pair run   #r7/2
        jrun 6h, tcs
tcn:    djnz r3, tc
eop:    nop                          #r7/2
        pin  DP=0, DM=0              #r7
        nop                          #r7
        pin  DP=0, DM=1              #r7
        pin  DP=z, DM=z              #r7
        jmp  next
tcs:    nop                          #r7/2
        outs DP, nrzi pair run       #r7/2
        jmp  tcn
send:   ldi  r3, 8
sb:     nop                          #r7/2
        out  DP, r0, nrzi pair run crc   #r7/2
        jrun 6h, stuff
sbn:    djnz r3, sb
        jr   r6
stuff:  nop                          #r7/2
        outs DP, nrzi pair run       #r7/2  // six ones: stuff a zero
        jmp  sbn

// Clock recovery is one idea: every edge kills the sampler and starts a new one.
rx:     ldi  r7, 40
        ldi  r6, 36
        ldi  r1, 0x8005
        polyh r1
        ldi  r1, 0
        polyl r1
        ldi  r4, 0
        nop              #20
idle:   line 0                       // r4: 0 hunting for SYNC, 1 PID, 2 payload
        ldi  r0, 0xffff
cdr:    nop              @any DP
        cut
        spin samp
        jmp  cdr
samp:   nop              #r7/2
s1:     in   DP, r1, pair hold
        jt   se0
        jrun 6h, unstuff
        in   DP, r0, nrzi run crc    #4  // later in time = lower priority: a transmitter goes first
        jz   r4, sync
        djnz r3, s2
        push r0, 0, hi
        ldi  r3, 8
        teq  r4, 1
        jnt  s2
        ldi  r4, 2
        crc1
s2:     nop              #r6
        jmp  s1
unstuff: in  DP, r1, nrzi run hold  #4
        jmp  s2
sync:   mov  r1, r0
        shr  r1, 8
        teq  r1, 0x80               // seven zeros and a one
        jnt  s2
        ldi  r4, 1
        ldi  r3, 8
        jmp  s2
se0:    jz   r4, fin                 // not in a packet
        crchi r1
        ldi  r2, 0x800D              // CRC16 residue
        teq  r1, r2
        jt   ok
        sig  2
        jmp  fin
ok:     sig  1
fin:    ldi  r4, 0
        nop              #r7
        nop              #r7
        usurp idle
