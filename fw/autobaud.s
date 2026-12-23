// What speed is this line?  Four receivers listen at once, each believing in a
// different baud rate.  A framing error kills a belief.  The first to read
// four clean bytes kills its rivals, reports, and carries on as the receiver.
.pin RX 8
.equ H0 6250
.equ H1 3125
.equ H2 1042
.equ H3 521
judge:  spin h0, 0
        spin h1, 1
        spin h2, 2
        spin h3, 3
        nop              join        // everyone died: try again
        jmp  judge
h0:     ldi  r7, H0                // 9600
        jmp  listen
h1:     ldi  r7, H1                // 19200
        jmp  listen
h2:     ldi  r7, H2                // 57600
        jmp  listen
h3:     ldi  r7, H3                 // 115200
listen: ldi  r5, 4
        nop              @hi RX
wait:   nop              @neg RX
        nop              #r7/2
        jhi  RX, dead                // the start bit did not last
        nop              #r7
        setn 8
        in   RX, r0      #r7   loop0
        jlo  RX, dead
        djnz r5, wait
        usurp won
dead:   nop              end
// The winner's channel number tells the host the speed: 0 = 9600 ... 3 = 115200.
won:    sig  4
frame:  push r0, 0, hi
got:    nop              @neg RX
        nop              #r7*1.5
        setn 8
        in   RX, r0      #r7   loop0
        jhi  RX, frame
        nop              @hi RX
        jmp  got
