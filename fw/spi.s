// SPI controller, any mode.  Host sends: length, then that many bytes.
.pin SCK  0
.pin MOSI 1
.pin MISO 2
.pin CS   3
.equ HALF 15                    // 2 MHz at 60 MHz
.equ A 0                        // clock level in the first half of a bit
.equ B 1                        //  ... and in the second half
.equ IDLE 0                     // mode 0: 0 1 0   1: 1 0 0   2: 1 0 1   3: 0 1 1
spi:    ldi  r7, HALF
        pin  CS=1, SCK=IDLE
next:   pop  r2, 0
        and  r2, 0xff
        pin  CS=0        #r7
byte:   pop  r0, 0
        setn 8
bit:    out  MOSI, r0, msb
        pin  SCK=A       #r7
        pin  SCK=B       #r7
        in   MISO, r1, msb     loop3
        push r1, 0
        djnz r2, byte
        pin  SCK=IDLE    #r7
        pin  CS=1        #r7
        jmp  next
