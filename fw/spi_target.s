// SPI target, mode 0.  CS going high at any moment simply kills the shifter.
.pin SCK  0
.pin MOSI 1
.pin MISO 2
.pin CS   3
target: pin  MISO=z
idle:   nop              @neg CS
        spin shift
        nop              @pos CS
        cut
        pin  MISO=z
        jmp  idle
shift:  pop  r0, 0, try
        setn 8
        out  MISO, r0, msb   @pos SCK
        in   MOSI, r1, msb   @neg SCK   loop1
        push r1, 0
        jmp  shift
