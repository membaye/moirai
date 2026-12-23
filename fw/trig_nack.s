// A trigger for the trace: watch an I2C bus without touching it, and freeze
// the trace when an address is not acknowledged.  What led up to it stays.
.pin SCL 0
.pin SDA 1
sniff:  nop              @neg SDA
        jlo  SCL, sniff           // SDA fell with SCL high: START
        nop              @lo SCL
        setn 8
        nop              @pos SCL
        in   SDA, r0, msb    @neg SCL   loop1
        nop              @pos SCL   // the acknowledge bit
        jlo  SDA, sniff
        and  r0, 0xff
        pushw r0, 0               // the address nobody answered
        freeze
        jmp  sniff
