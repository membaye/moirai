// Quad SPI flash, fast read with four data lines (command 6Bh).
// Host sends: count, then three address bytes.  Reply: that many bytes.
.pin IO  0                      // IO0..IO3 are pins 0..3
.pin SCK 4
.pin CS  5
.equ HALF 12
qspi:   ldi  r7, HALF
        pin  CS=1, SCK=0
        relw IO, 4
next:   pop  r5, 0
        and  r5, 0xff
        pin  CS=0        #r7
        ldi  r0, 0x6B00
        call r6, send
        ldi  r4, 3
adr:    pop  r0, 0
        call r6, send
        djnz r4, adr
        relw IO, 4
        setn 8                    // eight dummy clocks
        pin  SCK=0       #r7
        pin  SCK=1       #r7  loop1
byte:   setn 2
        pin  SCK=0       #r7      // the flash puts out four bits on each falling edge
        pin  SCK=1       #r7
        nop
        inw  IO, r1, 4 msb    loop3
        push r1, 0
        djnz r5, byte
        pin  SCK=0       #r7
        pin  CS=1        #r7
        jmp  next
send:   ldi  r3, 8                // one byte from the top of r0, on IO0
sb:     out  IO, r0, msb
        pin  SCK=0       #r7
        pin  SCK=1       #r7
        djnz r3, sb
        jr   r6
