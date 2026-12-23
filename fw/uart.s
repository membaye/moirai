// UART, 8N1, full duplex.  Host: ch0 in = bytes to send, ch0 out = bytes received.
.pin TX 8                       // uo[0]
.pin RX 8                       // ui[0]
.equ BIT 521                    // 115200 baud at 60 MHz
uart:   ldi  r7, BIT
        spin rx
tx:     pin  TX=1
next:   pop  r0, 0
        pin  TX=0        #r7
        setn 8
        out  TX, r0      #r7   loop0
        pin  TX=1        #r7
        jmp  next
rx:     nop              @hi RX
frame:  nop              @neg RX
        nop              #r7*1.5
        setn 8
        in   RX, r1      #r7   loop0
        jlo  RX, bad            // stop bit must be high
        push r1, 0, hi
        jmp  frame
bad:    sig  1
        jmp  rx
