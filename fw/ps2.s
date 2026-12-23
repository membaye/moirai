// PS/2 host.  The device clocks every bit, in both directions.
// Received bytes go to the host; sig 1 marks a parity or framing error.
// A byte from the host is sent by holding the clock low, which also stops the receiver.
.pin CLK 0
.pin DAT 1
.equ HOLD 6000                  // 100 us with the clock held low
ps2:    pin  CLK=z, DAT=z
main:   spin recv
        pop  r4, 0                // sleeps until the host has something to send
        cut                       // whatever the receiver was in the middle of
        ldi  r5, HOLD
        pin  CLK=0       #r5
        pin  DAT=0                // request to send, then let the device clock
        pin  CLK=z       #40
        ldi  r2, 0xff
        par  r4, r2               // T = parity of the data
        setn 8
        nop              @neg CLK
        out  DAT, r4          loop1
        nop              @neg CLK
        jt   even                 // odd parity: send 1 if the data has an even number of ones
        pin  DAT=z
        jmp  stop
even:   pin  DAT=0
stop:   nop              @neg CLK
        pin  DAT=z                // stop bit
        nop              @neg CLK // the device answers by pulling the data line low
        jhi  DAT, noack
        nop              @hi CLK
        jmp  main
noack:  sig  2
        jmp  main

recv:   nop              @neg CLK
        jhi  DAT, recv            // a start bit is low
        setn 9                    // eight data bits and the parity bit
        nop              @neg CLK
        in   DAT, r0          loop1
        ldi  r2, 0xff80
        par  r0, r2               // nine bits with odd parity: an odd number of ones
        nop              @neg CLK
        jlo  DAT, bad             // the stop bit is high
        jnt  bad
        shr  r0, 7
        push r0, 0
        jmp  recv
bad:    sig  1
        jmp  recv
