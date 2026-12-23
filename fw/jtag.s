// JTAG controller.  Host sends: bit count (1 to 8), TMS bits, TDI bits, least significant first.
// Reply: one byte with the TDO bits at its top.
.pin TCK 0
.pin TMS 1
.pin TDI 2
.pin TDO 3
.equ HALF 12
jtag:   ldi  r7, HALF
        pin  TCK=0, TMS=1
next:   pop  r3, 0
        and  r3, 15
        pop  r1, 0
        pop  r0, 0
bit:    out  TMS, r1
        out  TDI, r0
        pin  TCK=0       #r7      // the device changes TDO here ...
        pin  TCK=1       #r7      // ... and takes TMS and TDI here
        in   TDO, r2              // read just as the next falling edge is scheduled
        djnz r3, bit
        push r2, 0, hi
        jmp  next
