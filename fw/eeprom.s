// An I2C EEPROM: 256 bytes at address 0x50, kept in the data memory.
// Write: address byte, then data bytes.  Read: from the current address on.
.pin SCL 0
.pin SDA 1
.equ ADDR 0x50
ee:     pin  SDA=z
        ldi  r4, 0                // the memory address, as in the real part
idle:   nop              @neg SDA
        jlo  SCL, idle
start:  spin body
watch:  nop              @any SDA
        jlo  SCL, watch
        cut
        pin  SDA=z
        jlo  SDA, start           // fell: repeated START.  rose: STOP
        jmp  idle

body:   nop              @lo SCL
        call r6, byte             // device address and direction
        mov  r1, r0
        shr  r1, 1
        teq  r1, ADDR
        jnt  done                 // not for us
        pin  SDA=0       @pos SCL
        tbit r0, 0       @neg SCL
        jt   read
        pin  SDA=z
        call r6, byte             // memory address
        mov  r4, r0
        pin  SDA=0       @pos SCL
        nop              @neg SCL
write:  pin  SDA=z
        call r6, byte
        seek r4
        tput r0
        add  r4, 1
        and  r4, 0xff
        pin  SDA=0       @pos SCL
        nop              @neg SCL
        jmp  write
read:   seek r4
        tget r0
        shl  r0, 8
        add  r4, 1
        and  r4, 0xff
        setn 8
        out  SDA, r0, msb    @pos SCL
        nop              @neg SCL   loop1
        pin  SDA=z       @pos SCL
        in   SDA, r1, msb    @neg SCL
        jnt  read                 // ACK: another byte
done:   nop              end
byte:   setn 8
        nop              @pos SCL
        in   SDA, r0, msb    @neg SCL   loop1
        and  r0, 0xff
        jr   r6
