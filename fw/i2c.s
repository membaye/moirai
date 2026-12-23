// I2C controller.  Host sends: n, address byte, then n-1 data bytes for a write.
// Reply: data bytes for a read, then status (0 ok, 1 no ACK, 2 timed out).
.pin SCL 0
.pin SDA 1
.equ Q 75                       // half a bit at 400 kHz
.equ LIMIT 60000                // 1 ms: a target may stretch the clock, not hang us
ctrl:   ldi  r7, Q
        pin  SCL=z, SDA=z
next:   pop  r5, 0
        and  r5, 0xff
        ldi  r4, LIMIT
        spin job
        nop              #r4    // the job usurps this thread when it finishes
        cut
        ldi  r3, 2
        pin  SCL=z, SDA=z
        push r3, 0
        jmp  next

job:    pin  SDA=0       #r7    // START
        pin  SCL=0       #r7/2
        pop  r0, 0
        mov  r2, r0
        call r6, send
        jt   nack
        djnz r5, more
        jmp  good
more:   jb0  r2, rd
wr:     pop  r0, 0
        call r6, send
        jt   nack
        djnz r5, wr
good:   ldi  r3, 0
stop:   pin  SDA=0       #r7
        pin  SCL=z       @hi SCL
        nop              #r7
        pin  SDA=z       #r7
        push r3, 0
        usurp next
nack:   ldi  r3, 1
        jmp  stop
rd:     pin  SDA=z
        setn 8
        nop              #r7
        pin  SCL=z       @hi SCL
        in   SDA, r0, msb    #r7
        pin  SCL=0       #r7/2  loop3
        push r0, 0
        teq  r5, 1
        jt   last
        pin  SDA=0
last:   nop              #r7/2
        pin  SCL=z       @hi SCL
        nop              #r7
        pin  SCL=0       #r7/2
        djnz r5, rd
        jmp  good
send:   setn 8
        out  SDA, r0, msb    #r7
        pin  SCL=z       @hi SCL
        nop              #r7
        pin  SCL=0       #r7/2  loop3
        pin  SDA=z       #r7
        pin  SCL=z       @hi SCL
        nop              #r7
        in   SDA, r1, msb
        pin  SCL=0       #r7/2
        jr   r6
