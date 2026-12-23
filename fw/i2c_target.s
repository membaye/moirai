// I2C target.  START and STOP are races: a watcher runs beside the byte
// machine and kills it when SDA moves while SCL is high.
.pin SCL 0
.pin SDA 1
.equ ADDR 0x50
target: pin  SDA=z
idle:   nop              @neg SDA
        jlo  SCL, idle
start:  spin body
watch:  nop              @any SDA
        jlo  SCL, watch
        cut
        pin  SDA=z
        jlo  SDA, start          // fell: repeated START.  rose: STOP
        sig  2
        jmp  idle

body:   nop              @lo SCL
        setn 8
        nop              @pos SCL
        in   SDA, r0, msb    @neg SCL   loop1
        and  r0, 0xff
        mov  r1, r0
        shr  r1, 1
        teq  r1, ADDR
        jnt  done                // not for us; the watcher stays
        pin  SDA=0       @pos SCL
        tbit r0, 0       @neg SCL
        jt   read
write:  pin  SDA=z
        setn 8
        nop              @pos SCL
        in   SDA, r0, msb    @neg SCL   loop1
        push r0, 0
        pin  SDA=0       @pos SCL
        nop              @neg SCL
        jmp  write
read:   pop  r0, 0, try
        setn 8
        out  SDA, r0, msb    @pos SCL
        nop              @neg SCL   loop1
        pin  SDA=z       @pos SCL
        in   SDA, r1, msb    @neg SCL
        jnt  read                // ACK: another byte
done:   nop              end
